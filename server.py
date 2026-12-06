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
app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024  # Lost & Found photos: max 5 MB plus form data.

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
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS lost_found_posts (
                id BIGSERIAL PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                username TEXT,
                contact_visible BOOLEAN NOT NULL DEFAULT FALSE,
                item_type TEXT NOT NULL CHECK (item_type IN ('lost', 'found')),
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                location TEXT NOT NULL,
                photo_data BYTEA,
                photo_mime TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_lost_found_created
            ON lost_found_posts (status, created_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS library_books (
                id BIGSERIAL PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                title TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                file_id TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_size BIGINT NOT NULL DEFAULT 0,
                mime_type TEXT NOT NULL DEFAULT 'application/pdf',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TIMESTAMPTZ
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_library_books_status_created
            ON library_books (status, created_at DESC)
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


# ---------------------------------------------------------------------------
# LOST & FOUND — students can publish lost/found notices from the Mini App.
# Contact details are displayed only when the student explicitly opts in.
# ---------------------------------------------------------------------------
@app.errorhandler(413)
def request_entity_too_large(_error):
    return jsonify({"error": "Rasm hajmi 5 MB dan oshmasligi kerak."}), 413


@app.route("/api/lost-found", methods=["GET", "POST", "OPTIONS"])
def lost_found_api():
    if request.method == "OPTIONS":
        return "", 204

    if request.method == "GET":
        item_type = (request.args.get("type") or "all").strip().lower()
        if item_type not in ("all", "lost", "found"):
            return jsonify({"error": "E'lon turi noto'g'ri"}), 400
        try:
            query = """
                SELECT id, username, contact_visible, item_type, title,
                       description, location, photo_data IS NOT NULL AS has_photo,
                       created_at
                FROM lost_found_posts
                WHERE status = 'active'
            """
            params = {}
            if item_type != "all":
                query += " AND item_type = :item_type"
                params["item_type"] = item_type
            query += " ORDER BY created_at DESC LIMIT 100"
            with engine.connect() as conn:
                rows = conn.execute(text(query), params).mappings().all()

            items = [
                {
                    "id": row["id"],
                    "type": row["item_type"],
                    "title": row["title"],
                    "description": row["description"],
                    "location": row["location"],
                    "contact_username": row["username"] if row["contact_visible"] else None,
                    "photo_url": f"{request.host_url.rstrip('/')}/api/lost-found/{row['id']}/photo" if row["has_photo"] else None,
                    "created_at": row["created_at"].isoformat(),
                }
                for row in rows
            ]
            return jsonify({"success": True, "items": items})
        except Exception:
            app.logger.exception("Lost & Found e'lonlarini olishda xatolik")
            return jsonify({"error": "E'lonlarni yuklashda xatolik"}), 500

    user = check_telegram_data(request.form.get("initData", ""))
    if not user:
        return jsonify({"error": "Telegram tekshiruvi amalga oshmadi"}), 403

    item_type = (request.form.get("type") or "").strip().lower()
    title = (request.form.get("title") or "").strip()
    description = (request.form.get("description") or "").strip()
    location = (request.form.get("location") or "").strip()
    show_contact = request.form.get("show_contact") == "1"

    if item_type not in ("lost", "found"):
        return jsonify({"error": "Yo'qotdim yoki Topdim turini tanlang"}), 400
    if not title or not description or not location:
        return jsonify({"error": "Barcha majburiy maydonlarni to'ldiring"}), 400
    if len(title) > 100 or len(description) > 1000 or len(location) > 160:
        return jsonify({"error": "Matn maydonlaridan biri juda uzun"}), 400

    photo_data = None
    photo_mime = None
    uploaded_photo = request.files.get("photo")
    if uploaded_photo and uploaded_photo.filename:
        photo_mime = (uploaded_photo.mimetype or "").lower()
        if photo_mime not in ("image/jpeg", "image/png", "image/webp"):
            return jsonify({"error": "Faqat JPG, PNG yoki WEBP rasm yuboring"}), 400
        photo_data = uploaded_photo.stream.read(5 * 1024 * 1024 + 1)
        if len(photo_data) > 5 * 1024 * 1024:
            return jsonify({"error": "Rasm hajmi 5 MB dan oshmasligi kerak"}), 413
        signature_ok = (
            (photo_mime == "image/jpeg" and photo_data.startswith(b"\xff\xd8\xff"))
            or (photo_mime == "image/png" and photo_data.startswith(b"\x89PNG\r\n\x1a\n"))
            or (photo_mime == "image/webp" and photo_data.startswith(b"RIFF") and photo_data[8:12] == b"WEBP")
        )
        if not signature_ok:
            return jsonify({"error": "Rasm fayli formati noto'g'ri"}), 400

    telegram_id = int(user["id"])
    username = (user.get("username") or "").strip() if show_contact else None
    contact_visible = bool(show_contact and username)
    try:
        with engine.begin() as conn:
            item_id = conn.execute(
                text(
                    """
                    INSERT INTO lost_found_posts
                        (telegram_id, username, contact_visible, item_type,
                         title, description, location, photo_data, photo_mime)
                    VALUES
                        (:telegram_id, :username, :contact_visible, :item_type,
                         :title, :description, :location, :photo_data, :photo_mime)
                    RETURNING id
                    """
                ),
                {
                    "telegram_id": telegram_id,
                    "username": username,
                    "contact_visible": contact_visible,
                    "item_type": item_type,
                    "title": title,
                    "description": description,
                    "location": location,
                    "photo_data": photo_data,
                    "photo_mime": photo_mime,
                },
            ).scalar_one()
        # The listing is active immediately; send the director a heads-up separately.
        if DIRECTOR_ID > 0:
            try:
                kind_label = "YO‘QOTDIM" if item_type == "lost" else "TOPDIM"
                notice = (
                    f"🔎 YANGI LOST & FOUND E’LONI\n\n"
                    f"🆔 Raqami: #{item_id}\n"
                    f"📌 Turi: {kind_label}\n"
                    f"📦 Buyum: {title}\n"
                    f"📍 Joy: {location}\n"
                    f"📝 Tafsilot: {description[:700]}\n\n"
                    "E’lon Mini App'dagi Lost & Found bo‘limida ko‘rinadi."
                )
                bot.send_message(DIRECTOR_ID, notice)
            except Exception:
                app.logger.exception("Lost & Found haqida direktorga bildirishnoma yuborilmadi")

        return jsonify({"success": True, "id": item_id}), 201
    except Exception:
        app.logger.exception("Lost & Found e'lonini saqlashda xatolik")
        return jsonify({"error": "E'lonni saqlashda xatolik"}), 500


@app.route("/api/lost-found/<int:item_id>/photo", methods=["GET"])
def lost_found_photo(item_id):
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT photo_data, photo_mime FROM lost_found_posts WHERE id = :id AND status = 'active'"),
                {"id": item_id},
            ).mappings().first()
        if not row or not row["photo_data"]:
            return jsonify({"error": "Rasm topilmadi"}), 404
        return Response(
            bytes(row["photo_data"]),
            mimetype=row["photo_mime"] or "image/jpeg",
            headers={"Cache-Control": "public, max-age=300"},
        )
    except Exception:
        app.logger.exception("Lost & Found rasmini chiqarishda xatolik")
        return jsonify({"error": "Rasmni ochib bo'lmadi"}), 500


# ---------------------------------------------------------------------------
# LIBRARY — PDF books are submitted to the Telegram bot, reviewed by director,
# and only approved books appear in the student catalogue.
# ---------------------------------------------------------------------------
def _bot_secret_is_valid():
    supplied = request.headers.get("X-News-Bot-Secret", "")
    return bool(NEWS_BOT_SECRET) and hmac.compare_digest(supplied, NEWS_BOT_SECRET)


@app.route("/api/books", methods=["GET", "POST", "OPTIONS"])
def books_api():
    if request.method == "OPTIONS":
        return "", 204

    if request.method == "GET":
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    text(
                        """
                        SELECT id, title, author, description, file_name,
                               file_size, created_at
                        FROM library_books
                        WHERE status = 'approved'
                        ORDER BY created_at DESC
                        LIMIT 100
                        """
                    )
                ).mappings().all()
            books = [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "author": row["author"],
                    "description": row["description"],
                    "file_name": row["file_name"],
                    "file_size": row["file_size"],
                    "created_at": row["created_at"].isoformat(),
                }
                for row in rows
            ]
            return jsonify({"success": True, "books": books})
        except Exception:
            app.logger.exception("Kutubxona ro'yxatini olishda xatolik")
            return jsonify({"error": "Kitoblarni yuklashda xatolik"}), 500

    if not _bot_secret_is_valid():
        return jsonify({"error": "Bot ruxsati tasdiqlanmadi"}), 403

    data = request.get_json(silent=True) or {}
    try:
        telegram_id = int(data.get("telegram_id", 0))
        file_size = int(data.get("file_size", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Telegram ID yoki fayl hajmi noto'g'ri"}), 400

    file_id = str(data.get("file_id", "")).strip()
    file_name = str(data.get("file_name", "kitob.pdf")).strip()
    mime_type = str(data.get("mime_type", "")).lower().strip()
    title = str(data.get("title", "")).strip()
    author = str(data.get("author", "")).strip()
    description = str(data.get("description", "")).strip()

    if telegram_id <= 0 or not file_id or not title:
        return jsonify({"error": "Kitob ma'lumotlari to'liq emas"}), 400
    if mime_type != "application/pdf" or not file_name.lower().endswith(".pdf"):
        return jsonify({"error": "Faqat PDF kitoblar qabul qilinadi"}), 400
    if file_size <= 0 or file_size > 19 * 1024 * 1024:
        return jsonify({"error": "PDF hajmi 19 MB dan oshmasligi kerak"}), 400
    if len(title) > 180 or len(author) > 120 or len(description) > 700:
        return jsonify({"error": "Kitob ma'lumotlari juda uzun"}), 400

    try:
        with engine.begin() as conn:
            book_id = conn.execute(
                text(
                    """
                    INSERT INTO library_books
                        (telegram_id, title, author, description, file_id,
                         file_name, file_size, mime_type, status)
                    VALUES
                        (:telegram_id, :title, :author, :description, :file_id,
                         :file_name, :file_size, :mime_type, 'pending')
                    RETURNING id
                    """
                ),
                {
                    "telegram_id": telegram_id,
                    "title": title,
                    "author": author,
                    "description": description,
                    "file_id": file_id,
                    "file_name": file_name,
                    "file_size": file_size,
                    "mime_type": mime_type,
                },
            ).scalar_one()
        return jsonify({"success": True, "id": book_id, "status": "pending"}), 201
    except Exception:
        app.logger.exception("Kitobni kutubxonaga yuborishda xatolik")
        return jsonify({"error": "Kitobni saqlashda xatolik"}), 500


@app.route("/api/books/pending", methods=["GET", "OPTIONS"])
def pending_books_api():
    if request.method == "OPTIONS":
        return "", 204
    if not _bot_secret_is_valid():
        return jsonify({"error": "Bot ruxsati tasdiqlanmadi"}), 403
    try:
        telegram_id = int(request.args.get("telegram_id", "0"))
    except ValueError:
        return jsonify({"error": "Telegram ID noto'g'ri"}), 400
    if DIRECTOR_ID == 0 or telegram_id != DIRECTOR_ID:
        return jsonify({"error": "Faqat direktor kutayotgan kitoblarni ko'ra oladi"}), 403
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT id, title, author, description, file_id, file_name,
                           file_size, created_at
                    FROM library_books
                    WHERE status = 'pending'
                    ORDER BY created_at ASC
                    LIMIT 50
                    """
                )
            ).mappings().all()
        items = [
            {
                "id": row["id"], "title": row["title"], "author": row["author"],
                "description": row["description"], "file_id": row["file_id"],
                "file_name": row["file_name"], "file_size": row["file_size"],
                "created_at": row["created_at"].isoformat(),
            }
            for row in rows
        ]
        return jsonify({"success": True, "books": items})
    except Exception:
        app.logger.exception("Kutayotgan kitoblarni olishda xatolik")
        return jsonify({"error": "Kutayotgan kitoblarni olishda xatolik"}), 500


@app.route("/api/books/<int:book_id>/review", methods=["POST", "OPTIONS"])
def review_book_api(book_id):
    if request.method == "OPTIONS":
        return "", 204
    if not _bot_secret_is_valid():
        return jsonify({"error": "Bot ruxsati tasdiqlanmadi"}), 403
    data = request.get_json(silent=True) or {}
    try:
        telegram_id = int(data.get("telegram_id", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Telegram ID noto'g'ri"}), 400
    if DIRECTOR_ID == 0 or telegram_id != DIRECTOR_ID:
        return jsonify({"error": "Faqat direktor kitobni tekshira oladi"}), 403
    status = data.get("status")
    if status not in ("approved", "rejected"):
        return jsonify({"error": "Tekshiruv holati noto'g'ri"}), 400
    try:
        with engine.begin() as conn:
            result = conn.execute(
                text(
                    """
                    UPDATE library_books
                    SET status = :status, reviewed_at = CURRENT_TIMESTAMP
                    WHERE id = :id AND status = 'pending'
                    """
                ),
                {"id": book_id, "status": status},
            )
            if result.rowcount == 0:
                return jsonify({"error": "Kutayotgan kitob topilmadi"}), 404
        return jsonify({"success": True, "id": book_id, "status": status})
    except Exception:
        app.logger.exception("Kitobni tasdiqlashda xatolik")
        return jsonify({"error": "Kitob holatini yangilashda xatolik"}), 500


@app.route("/api/books/manage", methods=["GET", "OPTIONS"])
def manage_books_api():
    """List all library submissions for the verified director bot only."""
    if request.method == "OPTIONS":
        return "", 204
    if not _bot_secret_is_valid():
        return jsonify({"error": "Bot ruxsati tasdiqlanmadi"}), 403

    try:
        telegram_id = int(request.args.get("telegram_id", "0"))
    except (TypeError, ValueError):
        return jsonify({"error": "Telegram ID noto'g'ri"}), 400

    if DIRECTOR_ID == 0 or telegram_id != DIRECTOR_ID:
        return jsonify({"error": "Faqat direktor kitoblarni boshqara oladi"}), 403

    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT id, title, author, status, created_at
                    FROM library_books
                    ORDER BY created_at DESC
                    LIMIT 100
                    """
                )
            ).mappings().all()

        items = [
            {
                "id": row["id"],
                "title": row["title"],
                "author": row["author"],
                "status": row["status"],
                "created_at": row["created_at"].isoformat(),
            }
            for row in rows
        ]
        return jsonify({"success": True, "books": items})
    except Exception:
        app.logger.exception("Kitoblar ro'yxatini olishda xatolik")
        return jsonify({"error": "Kitoblar ro'yxatini olishda xatolik"}), 500


@app.route("/api/books/<int:book_id>", methods=["DELETE", "OPTIONS"])
def delete_book_api(book_id):
    """Permanently remove a library entry after secret and director checks."""
    if request.method == "OPTIONS":
        return "", 204
    if not _bot_secret_is_valid():
        return jsonify({"error": "Bot ruxsati tasdiqlanmadi"}), 403

    data = request.get_json(silent=True) or {}
    try:
        telegram_id = int(data.get("telegram_id", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Telegram ID noto'g'ri"}), 400

    if DIRECTOR_ID == 0 or telegram_id != DIRECTOR_ID:
        return jsonify({"error": "Faqat direktor kitobni o'chira oladi"}), 403

    try:
        with engine.begin() as conn:
            result = conn.execute(
                text("DELETE FROM library_books WHERE id = :id"),
                {"id": book_id},
            )
            if result.rowcount == 0:
                return jsonify({"error": "Kitob topilmadi yoki avval o'chirilgan"}), 404

        return jsonify({
            "success": True,
            "id": book_id,
            "message": "Kitob kutubxonadan o'chirildi",
        })
    except Exception:
        app.logger.exception("Kitobni o'chirishda xatolik")
        return jsonify({"error": "Kitobni o'chirishda xatolik"}), 500


@app.route("/api/books/<int:book_id>/file", methods=["GET"])
def book_pdf_file(book_id):
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT file_id, file_name, file_size
                    FROM library_books
                    WHERE id = :id AND status = 'approved'
                    """
                ),
                {"id": book_id},
            ).mappings().first()
        if not row:
            return jsonify({"error": "Kitob topilmadi yoki hali tasdiqlanmagan"}), 404

        get_file_url = (
            f"https://api.telegram.org/bot{TOKEN}/getFile?file_id={quote(row['file_id'], safe='')}"
        )
        with urlopen(get_file_url, timeout=25) as telegram_response:
            telegram_result = json.loads(telegram_response.read().decode("utf-8"))
        if not telegram_result.get("ok"):
            return jsonify({"error": "Telegram PDF manzilini bermadi"}), 502
        file_path = telegram_result.get("result", {}).get("file_path")
        if not file_path:
            return jsonify({"error": "PDF fayl manzili topilmadi"}), 502

        download_url = f"https://api.telegram.org/file/bot{TOKEN}/{file_path}"
        with urlopen(download_url, timeout=45) as telegram_file:
            pdf_bytes = telegram_file.read(20 * 1024 * 1024 + 1)
        if len(pdf_bytes) > 20 * 1024 * 1024:
            return jsonify({"error": "PDF hajmi o'qish uchun juda katta"}), 413
        if not pdf_bytes.startswith(b"%PDF-"):
            return jsonify({"error": "Telegramdan qaytgan fayl PDF emas"}), 502

        safe_name = "".join(ch for ch in row["file_name"] if ch.isalnum() or ch in " ._()-")
        safe_name = (safe_name.strip() or f"book-{book_id}.pdf")[:120]
        disposition_name = quote(safe_name)
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={
                "Content-Disposition": f"inline; filename=\"book-{book_id}.pdf\"; filename*=UTF-8''{disposition_name}",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, max-age=300",
            },
        )
    except Exception:
        app.logger.exception("PDF kitobni yuklashda xatolik")
        return jsonify({"error": "Kitob PDF faylini ochib bo'lmadi"}), 502


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False,
    )
