import os
import hmac
import hashlib
import json
import time
from urllib.parse import parse_qsl

import telebot
from flask import Flask, request, jsonify
from flask_cors import CORS
from sqlalchemy import create_engine, text
app = Flask(__name__)

CORS(app, resources={
  r"/api/.*": {
        "origins": "https://hakomnokim-collab.github.io"
    }
})
# NEON POSTGRESQL BAZASIGA ULANISH
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL sozlanmagan")

if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1
    )

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgres://",
        "postgresql+psycopg://",
        1
    )

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True
)
# ARIZALAR JADVALINI YARATISH
with engine.begin() as conn:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS appointments (
            id BIGSERIAL PRIMARY KEY,
            telegram_id BIGINT NOT NULL,
            student_name TEXT NOT NULL,
            course TEXT NOT NULL,
            appointment_date DATE NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Kutilmoqda',
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        )
    """))

    conn.execute(text("""
        CREATE INDEX IF NOT EXISTS idx_appointments_telegram_id
        ON appointments (telegram_id)
    """))

TOKEN = os.getenv("BOT_TOKEN")
GROUP_ID = -1006028431995
DIRECTOR_ID = int(os.getenv("DIRECTOR_ID", "0"))
if not TOKEN:
    raise RuntimeError("BOT_TOKEN sozlanmagan")

bot = telebot.TeleBot(TOKEN)

def check_telegram_data(init_data):
    try:
        data = dict(parse_qsl(init_data))
        received_hash = data.pop("hash")

        check_string = "\n".join(
            f"{key}={value}"
            for key, value in sorted(data.items())
        )

        secret_key = hmac.new(
            b"WebAppData",
            TOKEN.encode(),
            hashlib.sha256
        ).digest()

        calculated_hash = hmac.new(
            secret_key,
            check_string.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            return None

        auth_date = int(data["auth_date"])

        if time.time() - auth_date > 86400:
            return None

        return json.loads(data["user"])

    except Exception:
        return None


@app.route("/")
def home():
    return "Islamic Lyceum server ishlayapti!"


@app.route("/api/appointment", methods=["POST", "OPTIONS"])
def appointment():
    if request.method == "OPTIONS":
        return "", 204

    data = request.get_json(silent=True) or {}
    user = check_telegram_data(data.get("initData", ""))

    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    name = str(data.get("name", "")).strip()
    course = str(data.get("course", "")).strip()
    appointment_date = str(data.get("date", "")).strip()
    reason = str(data.get("reason", "")).strip()

    if not all([name, course, appointment_date, reason]):
        return jsonify({"error": "Barcha maydonlarni to‘ldiring"}), 400

    if any(len(x) > 1000 for x in [name, course, appointment_date, reason]):
        return jsonify({"error": "Ma'lumot juda uzun"}), 400

    try:
        with engine.begin() as conn:
            appointment_id = conn.execute(
                text("""
                    INSERT INTO appointments
                    (telegram_id, student_name, course, appointment_date, reason)
                    VALUES
                    (:telegram_id, :name, :course,
                     CAST(:appointment_date AS DATE), :reason)
                    RETURNING id
                """),
                {
                    "telegram_id": int(user["id"]),
                    "name": name,
                    "course": course,
                    "appointment_date": appointment_date,
                    "reason": reason
                }
            ).scalar_one()

    except Exception:
        app.logger.exception("Arizani bazaga saqlashda xatolik")
        return jsonify({"error": "Arizani saqlashda xatolik"}), 500

    message = (
        "📩 YANGI DIREKTOR QABULI ARIZASI\n\n"
        f"🆔 Ariza raqami: {appointment_id}\n"
        f"👤 Ism-familiya: {name}\n"
        f"🎓 Kurs/guruh: {course}\n"
        f"📅 Sana: {appointment_date}\n"
        f"📝 Sabab: {reason}\n"
        f"🆔 Telegram ID: {user['id']}\n"
        "⏳ Holati: Kutilmoqda"
    )

    try:
        bot.send_message(GROUP_ID, message)
    except Exception:
        app.logger.exception("Guruhga xabar yuborilmadi")
        return jsonify({
            "success": True,
            "id": appointment_id,
            "message": "Ariza saqlandi, lekin guruhga xabar yuborilmadi."
        }), 201

    return jsonify({
        "success": True,
        "id": appointment_id,
        "message": "Arizangiz muvaffaqiyatli saqlandi!"
    }), 201

@app.route("/api/my-appointments", methods=["POST", "OPTIONS"])
def my_appointments():
    if request.method == "OPTIONS":
        return "", 204

    data = request.get_json(silent=True) or {}
    user = check_telegram_data(data.get("initData", ""))

    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, student_name, course,
                           appointment_date, reason, status, created_at
                    FROM appointments
                    WHERE telegram_id = :telegram_id
                    ORDER BY created_at DESC
                """),
                {"telegram_id": int(user["id"])}
            ).mappings().all()

        appointments = [
            {
                "id": row["id"],
                "name": row["student_name"],
                "course": row["course"],
                "date": row["appointment_date"].isoformat(),
                "reason": row["reason"],
                "status": row["status"],
                "created_at": row["created_at"].isoformat()
            }
            for row in rows
        ]

        return jsonify({
            "success": True,
            "appointments": appointments
        })

    except Exception:
        app.logger.exception("Arizalarni olishda xatolik")
        return jsonify({
            "error": "Arizalarni olishda xatolik"
        }), 500

@app.route("/api/director-appointments", methods=["POST", "OPTIONS"])
def director_appointments():
    if request.method == "OPTIONS":
        return "", 204

    data = request.get_json(silent=True) or {}
    user = check_telegram_data(data.get("initData", ""))

    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    if int(user["id"]) != DIRECTOR_ID:
        return jsonify({"error": "Ruxsat berilmagan"}), 403

    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, student_name, course,
                           appointment_date, reason, status
                    FROM appointments
                    ORDER BY created_at DESC
                """)
            ).mappings().all()

        appointments = [
            {
                "id": row["id"],
                "name": row["student_name"],
                "course": row["course"],
                "date": row["appointment_date"].isoformat(),
                "reason": row["reason"],
                "status": row["status"]
            }
            for row in rows
        ]

        return jsonify({
            "success": True,
            "appointments": appointments
        })

    except Exception:
        app.logger.exception("Direktor arizalarini olishda xatolik")
        return jsonify({"error": "Server xatoligi"}), 500
# DIREKTOR BARCHA ARIZALARNI KO'RADI
@app.route("/api/director-appointments", methods=["POST", "OPTIONS"])
def director_appointments():
    if request.method == "OPTIONS":
        return "", 204

    data = request.get_json(silent=True) or {}
    user = check_telegram_data(data.get("initData", ""))

    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    if int(user["id"]) != DIRECTOR_ID:
        return jsonify({"error": "Ruxsat berilmagan"}), 403

    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, student_name, course,
                           appointment_date, reason, status
                    FROM appointments
                    ORDER BY created_at DESC
                """)
            ).mappings().all()

        appointments = [
            {
                "id": row["id"],
                "name": row["student_name"],
                "course": row["course"],
                "date": row["appointment_date"].isoformat(),
                "reason": row["reason"],
                "status": row["status"]
            }
            for row in rows
        ]

        return jsonify({
            "success": True,
            "appointments": appointments
        })

    except Exception:
        app.logger.exception("Direktor arizalarini olishda xatolik")
        return jsonify({"error": "Server xatoligi"}), 500


# ARIZA HOLATINI O'ZGARTIRISH
@app.route("/api/update-appointment-status", methods=["POST", "OPTIONS"])
def update_appointment_status():
    if request.method == "OPTIONS":
        return "", 204

    data = request.get_json(silent=True) or {}
    user = check_telegram_data(data.get("initData", ""))

    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    if int(user["id"]) != DIRECTOR_ID:
        return jsonify({"error": "Ruxsat berilmagan"}), 403

    try:
        appointment_id = int(data.get("appointment_id", 0))
    except (ValueError, TypeError):
        return jsonify({"error": "Ariza raqami noto‘g‘ri"}), 400

    status = data.get("status")

    if appointment_id <= 0:
        return jsonify({"error": "Ariza raqami noto‘g‘ri"}), 400

    if status not in ["Qabul qilindi", "Rad etildi"]:
        return jsonify({"error": "Holat noto‘g‘ri"}), 400

    try:
        with engine.begin() as conn:
            result = conn.execute(
                text("""
                    UPDATE appointments
                    SET status = :status
                    WHERE id = :appointment_id
                """),
                {
                    "status": status,
                    "appointment_id": appointment_id
                }
            )

            if result.rowcount == 0:
                return jsonify({"error": "Ariza topilmadi"}), 404

        return jsonify({
            "success": True,
            "message": "Ariza holati yangilandi",
            "status": status
        })

    except Exception:
        app.logger.exception("Ariza holatini yangilashda xatolik")
        return jsonify({"error": "Server xatoligi"}), 500


# SERVERNI ISHGA TUSHIRISH
if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
