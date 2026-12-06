import os
import hmac
import hashlib
import json
import time
from datetime import date
from urllib.parse import parse_qsl, quote
from urllib.request import urlopen

import telebot
from flask import Flask, request, jsonify, Response
from flask_cors import CORS
from sqlalchemy import create_engine, text

app = Flask(__name__)

CORS(
    app,
    resources={
        r"/api/.*": {
            "origins": "https://hakomnokim-collab.github.io"
        }
    },
)

# Environment variables
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("BOT_TOKEN sozlanmagan")

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL sozlanmagan")

# Remove surrounding quotes if they were accidentally included in Render.
if len(DATABASE_URL) >= 2 and DATABASE_URL[0] == DATABASE_URL[-1] and DATABASE_URL[0] in ("'", '"'):
    DATABASE_URL = DATABASE_URL[1:-1]

# Use the psycopg 3 driver installed through requirements.txt.
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgres://", "postgresql+psycopg://", 1
    )
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgresql://", "postgresql+psycopg://", 1
    )
elif not DATABASE_URL.startswith("postgresql+psycopg://"):
    raise RuntimeError("DATABASE_URL PostgreSQL manzili noto‘g‘ri")

GROUP_ID = -1006028431995
try:
    DIRECTOR_ID = int(os.getenv("DIRECTOR_ID", "0"))
except ValueError as exc:
    raise RuntimeError("DIRECTOR_ID raqam bo‘lishi kerak") from exc
NEWS_BOT_SECRET = os.getenv("NEWS_BOT_SECRET", "").strip()

bot = telebot.TeleBot(TOKEN)
engine = create_engine(DATABASE_URL, pool_pre_ping=True)

# Create the appointments table and its lookup index.
with engine.begin() as conn:
    conn.execute(
        text(
            """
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
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_appointments_telegram_id
            ON appointments (telegram_id)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS news_posts (
                id BIGSERIAL PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                photo_file_id TEXT NOT NULL,
                caption TEXT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )


def check_telegram_data(init_data):
    """Validate Telegram Mini App initData and return its user object."""
    try:
        if not isinstance(init_data, str) or not init_data:
            return None

        data = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = data.pop("hash", None)
        if not received_hash:
            return None

        user_json = data.get("user")
        auth_date_value = data.get("auth_date")
        if not user_json or not auth_date_value:
            return None

        check_string = "\n".join(
            f"{key}={value}" for key, value in sorted(data.items())
        )
        secret_key = hmac.new(
            b"WebAppData", TOKEN.encode("utf-8"), hashlib.sha256
        ).digest()
        calculated_hash = hmac.new(
            secret_key, check_string.encode("utf-8"), hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            return None

        auth_date = int(auth_date_value)
        age_seconds = time.time() - auth_date
        if age_seconds < -60 or age_seconds > 86400:
            return None

        user = json.loads(user_json)
        if not isinstance(user, dict) or "id" not in user:
            return None
        return user
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None
    except Exception:
        app.logger.exception("Telegram initData tekshiruvida xatolik")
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

    if any(len(value) > 1000 for value in [name, course, appointment_date, reason]):
        return jsonify({"error": "Ma'lumot juda uzun"}), 400

    try:
        parsed_date = date.fromisoformat(appointment_date)
    except ValueError:
        return jsonify({"error": "Qabul sanasi noto‘g‘ri"}), 400

    try:
        with engine.begin() as conn:
            appointment_id = conn.execute(
                text(
                    """
                    INSERT INTO appointments
                        (telegram_id, student_name, course, appointment_date, reason)
                    VALUES
                        (:telegram_id, :name, :course, :appointment_date, :reason)
                    RETURNING id
                    """
                ),
                {
                    "telegram_id": int(user["id"]),
                    "name": name,
                    "course": course,
                    "appointment_date": parsed_date,
                    "reason": reason,
                },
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
        return jsonify(
            {
                "success": True,
                "id": appointment_id,
                "message": "Ariza saqlandi, lekin guruhga xabar yuborilmadi.",
            }
        ), 201

    return jsonify(
        {
            "success": True,
            "id": appointment_id,
            "message": "Arizangiz muvaffaqiyatli saqlandi!",
        }
    ), 201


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
                text(
                    """
                    SELECT id, student_name, course, appointment_date,
                           reason, status, created_at
                    FROM appointments
                    WHERE telegram_id = :telegram_id
                    ORDER BY created_at DESC
                    """
                ),
                {"telegram_id": int(user["id"])},
            ).mappings().all()

        appointments = [
            {
                "id": row["id"],
                "name": row["student_name"],
                "course": row["course"],
                "date": row["appointment_date"].isoformat(),
                "reason": row["reason"],
                "status": row["status"],
                "created_at": row["created_at"].isoformat(),
            }
            for row in rows
        ]
        return jsonify({"success": True, "appointments": appointments})
    except Exception:
        app.logger.exception("Arizalarni olishda xatolik")
        return jsonify({"error": "Arizalarni olishda xatolik"}), 500


@app.route("/api/director-appointments", methods=["POST", "OPTIONS"])
def director_appointments():
    if request.method == "OPTIONS":
        return "", 204

    data = request.get_json(silent=True) or {}
    user = check_telegram_data(data.get("initData", ""))
    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    if DIRECTOR_ID == 0 or int(user["id"]) != DIRECTOR_ID:
        return jsonify({"error": "Ruxsat berilmagan"}), 403

    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT id, student_name, course, appointment_date,
                           reason, status
                    FROM appointments
                    ORDER BY created_at DESC
                    """
                )
            ).mappings().all()

        appointments = [
            {
                "id": row["id"],
                "name": row["student_name"],
                "course": row["course"],
                "date": row["appointment_date"].isoformat(),
                "reason": row["reason"],
                "status": row["status"],
            }
            for row in rows
        ]
        return jsonify({"success": True, "appointments": appointments})
    except Exception:
        app.logger.exception("Direktor arizalarini olishda xatolik")
        return jsonify({"error": "Server xatoligi"}), 500


@app.route("/api/update-appointment-status", methods=["POST", "OPTIONS"])
def update_appointment_status():
    if request.method == "OPTIONS":
        return "", 204

    data = request.get_json(silent=True) or {}
    user = check_telegram_data(data.get("initData", ""))
    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    if DIRECTOR_ID == 0 or int(user["id"]) != DIRECTOR_ID:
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
                text(
                    """
                    UPDATE appointments
                    SET status = :status
                    WHERE id = :appointment_id
                    """
                ),
                {"status": status, "appointment_id": appointment_id},
            )
            if result.rowcount == 0:
                return jsonify({"error": "Ariza topilmadi"}), 404

        return jsonify(
            {
                "success": True,
                "message": "Ariza holati yangilandi",
                "status": status,
            }
        )
    except Exception:
        app.logger.exception("Ariza holatini yangilashda xatolik")
        return jsonify({"error": "Server xatoligi"}), 500


@app.route("/api/news", methods=["GET", "POST", "OPTIONS"])
def news_api():
    if request.method == "OPTIONS":
        return "", 204

    if request.method == "GET":
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    text(
                        """
                        SELECT id, caption, created_at
                        FROM news_posts
                        ORDER BY created_at DESC
                        LIMIT 30
                        """
                    )
                ).mappings().all()

            items = [
                {
                    "id": row["id"],
                    "caption": row["caption"],
                    "created_at": row["created_at"].isoformat(),
                    "photo_url": f"{request.host_url.rstrip('/')}/api/news/{row['id']}/photo",
                }
                for row in rows
            ]
            return jsonify({"success": True, "news": items})
        except Exception:
            app.logger.exception("Yangiliklarni olishda xatolik")
            return jsonify({"error": "Yangiliklarni olishda xatolik"}), 500

    if not NEWS_BOT_SECRET:
        return jsonify({"error": "NEWS_BOT_SECRET serverda sozlanmagan"}), 503

    supplied_secret = request.headers.get("X-News-Bot-Secret", "")
    if not hmac.compare_digest(supplied_secret, NEWS_BOT_SECRET):
        return jsonify({"error": "Ruxsat berilmagan"}), 403

    data = request.get_json(silent=True) or {}
    try:
        telegram_id = int(data.get("telegram_id", 0))
    except (ValueError, TypeError):
        return jsonify({"error": "Telegram ID noto‘g‘ri"}), 400

    if DIRECTOR_ID == 0 or telegram_id != DIRECTOR_ID:
        return jsonify({"error": "Faqat direktor yangilik joylay oladi"}), 403

    photo_file_id = str(data.get("photo_file_id", "")).strip()
    caption = str(data.get("caption", "")).strip()
    if not photo_file_id:
        return jsonify({"error": "Rasm topilmadi"}), 400
    if not caption:
        return jsonify({"error": "Rasmga izoh yozing"}), 400
    if len(caption) > 1024:
        return jsonify({"error": "Izoh 1024 belgidan oshmasligi kerak"}), 400
    if len(photo_file_id) > 1000:
        return jsonify({"error": "Rasm identifikatori noto‘g‘ri"}), 400

    try:
        with engine.begin() as conn:
            news_id = conn.execute(
                text(
                    """
                    INSERT INTO news_posts (telegram_id, photo_file_id, caption)
                    VALUES (:telegram_id, :photo_file_id, :caption)
                    RETURNING id
                    """
                ),
                {
                    "telegram_id": telegram_id,
                    "photo_file_id": photo_file_id,
                    "caption": caption,
                },
            ).scalar_one()
        return jsonify({"success": True, "id": news_id}), 201
    except Exception:
        app.logger.exception("Yangilikni saqlashda xatolik")
        return jsonify({"error": "Yangilikni saqlashda xatolik"}), 500


@app.route("/api/news/<int:news_id>", methods=["DELETE", "OPTIONS"])
def delete_news(news_id):
    """Delete one published news post; only the authenticated director bot can do this."""
    if request.method == "OPTIONS":
        return "", 204

    if not NEWS_BOT_SECRET:
        return jsonify({"error": "NEWS_BOT_SECRET serverda sozlanmagan"}), 503

    supplied_secret = request.headers.get("X-News-Bot-Secret", "")
    if not hmac.compare_digest(supplied_secret, NEWS_BOT_SECRET):
        return jsonify({"error": "Ruxsat berilmagan"}), 403

    data = request.get_json(silent=True) or {}
    try:
        telegram_id = int(data.get("telegram_id", 0))
    except (ValueError, TypeError):
        return jsonify({"error": "Telegram ID noto'g'ri"}), 400

    if DIRECTOR_ID == 0 or telegram_id != DIRECTOR_ID:
        return jsonify({"error": "Faqat direktor yangilikni o'chira oladi"}), 403

    try:
        with engine.begin() as conn:
            result = conn.execute(
                text("DELETE FROM news_posts WHERE id = :id"),
                {"id": news_id},
            )
            if result.rowcount == 0:
                return jsonify({"error": "Yangilik topilmadi"}), 404

        return jsonify({"success": True, "id": news_id, "message": "Yangilik o'chirildi"})
    except Exception:
        app.logger.exception("Yangilikni o'chirishda xatolik")
        return jsonify({"error": "Yangilikni o'chirishda xatolik"}), 500


@app.route("/api/news/<int:news_id>/photo", methods=["GET"])
def news_photo(news_id):
    try:
        with engine.connect() as conn:
            photo_file_id = conn.execute(
                text("SELECT photo_file_id FROM news_posts WHERE id = :id"),
                {"id": news_id},
            ).scalar_one_or_none()

        if not photo_file_id:
            return jsonify({"error": "Rasm topilmadi"}), 404

        get_file_url = (
            f"https://api.telegram.org/bot{TOKEN}/getFile?file_id={quote(photo_file_id, safe='')}"
        )
        with urlopen(get_file_url, timeout=20) as telegram_response:
            telegram_result = json.loads(telegram_response.read().decode("utf-8"))

        if not telegram_result.get("ok"):
            app.logger.error("Telegram getFile so‘rovi muvaffaqiyatsiz")
            return jsonify({"error": "Telegram rasmni bermadi"}), 502

        file_path = telegram_result.get("result", {}).get("file_path")
        if not file_path:
            return jsonify({"error": "Telegram fayl manzilini qaytarmadi"}), 502

        download_url = f"https://api.telegram.org/file/bot{TOKEN}/{file_path}"
        with urlopen(download_url, timeout=30) as telegram_file:
            image_bytes = telegram_file.read()
            content_type = telegram_file.headers.get("Content-Type", "image/jpeg")

        return Response(
            image_bytes,
            mimetype=content_type.split(";")[0],
            headers={"Cache-Control": "public, max-age=300"},
        )
    except Exception:
        app.logger.exception("Yangilik rasmini olishda xatolik")
        return jsonify({"error": "Rasmni yuklab bo‘lmadi"}), 502


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False,
    )
