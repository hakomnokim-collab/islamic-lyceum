import os

import requests
import telebot
from dotenv import load_dotenv
from telebot import types

load_dotenv()

# Secrets are read from environment variables; never paste them into chat or HTML.
TOKEN = os.getenv("BOT_TOKEN", "").strip()
DIRECTOR_ID = int(os.getenv("DIRECTOR_ID", "0"))
GROUP_ID = int(os.getenv("GROUP_ID", "-1006028431995"))
NEWS_BOT_SECRET = os.getenv("NEWS_BOT_SECRET", "").strip()

WEB_APP_URL = "https://hakomnokim-collab.github.io/islamic-lyceum/"
NEWS_API_URL = "https://islamic-lyceum-server.onrender.com/api/news"
BOOKS_API_URL = "https://islamic-lyceum-server.onrender.com/api/books"

if not TOKEN:
    raise RuntimeError("BOT_TOKEN sozlanmagan")

bot = telebot.TeleBot(TOKEN)


def is_director(message):
    return (
        DIRECTOR_ID != 0
        and message.from_user is not None
        and message.from_user.id == DIRECTOR_ID
    )


def notify_director_about_book(message, book_id, title, author, description, file_id):
    """Notify the closed group and send the PDF plus review controls to the director."""
    group_notified = False
    director_notified = False

    sender = message.from_user
    sender_name = " ".join(
        part for part in [getattr(sender, "first_name", ""), getattr(sender, "last_name", "")]
        if part
    ) or "O'quvchi"
    sender_username = getattr(sender, "username", None)
    sender_label = f"@{sender_username}" if sender_username else sender_name

    try:
        group_notice = (
            "📚 YANGI KITOB TAKLIF QILINDI\n\n"
            f"🆔 Ariza raqami: #{book_id}\n"
            f"📖 Kitob: {title}\n"
            f"✍️ Muallif: {author or 'Ko‘rsatilmagan'}\n"
            f"👤 Yuborgan: {sender_label}\n"
        )
        if description:
            group_notice += f"\n📝 Tavsif: {description}\n"
        group_notice += "\n⏳ Holati: direktor tekshiruvi kutilmoqda."
        bot.send_message(GROUP_ID, group_notice)
        group_notified = True
    except Exception as exc:
        print(f"Yopiq guruhga kitob xabari yuborilmadi: {type(exc).__name__}: {exc}")

    if DIRECTOR_ID > 0:
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"bookreview:{book_id}:approve"),
            types.InlineKeyboardButton("❌ Rad etish", callback_data=f"bookreview:{book_id}:reject"),
        )
        try:
            bot.send_document(
                DIRECTOR_ID,
                file_id,
                caption=f"📘 Tekshiruv uchun: #{book_id} — {title}",
            )
        except Exception as exc:
            print(f"Direktorga PDF yuborilmadi: {type(exc).__name__}: {exc}")

        try:
            notice = (
                f"📚 YANGI KITOB TAKLIFI\n\n"
                f"🆔 Raqami: #{book_id}\n"
                f"📖 Nomi: {title}\n"
                f"✍️ Muallif: {author or 'Ko‘rsatilmagan'}\n"
                f"👤 Yuborgan: {sender_label}\n"
            )
            if description:
                notice += f"\n📝 Tavsif: {description}\n"
            notice += "\nPDF faylni tekshirib, quyidagi tugmalardan birini tanlang."
            bot.send_message(DIRECTOR_ID, notice, reply_markup=markup)
            director_notified = True
        except Exception as exc:
            print(f"Direktorga shaxsiy bildirishnoma yuborilmadi: {type(exc).__name__}: {exc}")
    else:
        print("DIRECTOR_ID sozlanmagan: shaxsiy direktor bildirishnomasi yuborilmadi.")

    return {"group": group_notified, "director": director_notified}


@bot.message_handler(commands=["start"])
def start(message):
    bot.send_message(
        message.chat.id,
        "Assalomu alaykum! 🎓\n"
        "Islamic Lyceum rasmiy Mini App'iga xush kelibsiz!\n\n"
        "Mini App'ni ochish uchun pastdagi bot menyusidan foydalaning.\n"
        "📚 Kutubxonaga PDF kitob taklif qilish uchun /book buyrug‘ini yuboring.\n"
        + (
            "\nDirektor buyruqlari: /news, /deletenews, /pendingbooks, /deletebook"
            if is_director(message) else ""
        ),
        reply_markup=types.ReplyKeyboardRemove(),
    )


@bot.message_handler(commands=["id"])
def get_group_id(message):
    print("GURUH ID:", message.chat.id)
    bot.reply_to(message, "Guruh ID aniqlandi!")


@bot.message_handler(commands=["myid"])
def get_my_id(message):
    print("TELEGRAM ID:", message.from_user.id)
    bot.reply_to(message, "ID aniqlandi!")


@bot.message_handler(commands=["news"])
def news_help(message):
    if not is_director(message):
        bot.reply_to(message, "Bu buyruq faqat direktor uchun.")
        return

    bot.reply_to(
        message,
        "📰 Yangi yangilik joylash uchun bitta rasmni izohi bilan birga yuboring.\n\n"
        "Rasmni tanlaganda Caption / Izoh maydoniga matn yozing.",
    )


@bot.message_handler(commands=["deletenews"])
def delete_news_command(message):
    if message.chat.type != "private":
        return
    if not is_director(message):
        bot.reply_to(message, "Bu buyruq faqat direktor uchun.")
        return
    if not NEWS_BOT_SECRET:
        bot.reply_to(message, "NEWS_BOT_SECRET sozlanmagan.")
        return

    try:
        response = requests.get(NEWS_API_URL, timeout=20)
        result = response.json()
        if not response.ok:
            bot.reply_to(message, result.get("error", "Yangiliklarni olishda xatolik."))
            return

        news_items = result.get("news", [])
        if not news_items:
            bot.reply_to(message, "Hozircha o'chiriladigan yangilik yo'q.")
            return

        markup = types.InlineKeyboardMarkup(row_width=1)
        for item in news_items:
            news_id = int(item["id"])
            caption = " ".join(str(item.get("caption", "")).split())
            if len(caption) > 48:
                caption = caption[:45] + "..."
            button_text = f"🗑️ #{news_id} — {caption or 'Izohsiz yangilik'}"
            markup.add(
                types.InlineKeyboardButton(
                    button_text,
                    callback_data=f"newsdel:{news_id}",
                )
            )

        bot.reply_to(
            message,
            "Qaysi yangilikni o'chirmoqchisiz? Ro'yxatdan tanlang:",
            reply_markup=markup,
        )
    except (requests.RequestException, ValueError, KeyError, TypeError):
        bot.reply_to(message, "Yangiliklar ro'yxatini olishda xatolik yuz berdi.")


@bot.callback_query_handler(func=lambda call: call.data.startswith("newsdel:"))
def select_news_to_delete(call):
    if call.message is None or call.message.chat.type != "private":
        bot.answer_callback_query(call.id, "Bu amal shaxsiy chatda bajariladi.", show_alert=True)
        return
    if call.from_user.id != DIRECTOR_ID or DIRECTOR_ID == 0:
        bot.answer_callback_query(call.id, "Ruxsat berilmagan.", show_alert=True)
        return

    try:
        news_id = int(call.data.split(":", 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Yangilik raqami noto'g'ri.", show_alert=True)
        return

    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🗑️ Ha, o'chirish", callback_data=f"newsdel_confirm:{news_id}"),
        types.InlineKeyboardButton("Bekor qilish", callback_data="newsdel_cancel"),
    )
    bot.answer_callback_query(call.id)
    bot.edit_message_text(
        f"⚠️ #{news_id}-yangilikni o'chirishni tasdiqlaysizmi? Bu amalni ortga qaytarib bo'lmaydi.",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=markup,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("newsdel_confirm:"))
def confirm_news_delete(call):
    if call.message is None or call.message.chat.type != "private":
        bot.answer_callback_query(call.id, "Bu amal shaxsiy chatda bajariladi.", show_alert=True)
        return
    if call.from_user.id != DIRECTOR_ID or DIRECTOR_ID == 0:
        bot.answer_callback_query(call.id, "Ruxsat berilmagan.", show_alert=True)
        return
    if not NEWS_BOT_SECRET:
        bot.answer_callback_query(call.id, "NEWS_BOT_SECRET sozlanmagan.", show_alert=True)
        return

    try:
        news_id = int(call.data.split(":", 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Yangilik raqami noto'g'ri.", show_alert=True)
        return

    try:
        response = requests.delete(
            f"{NEWS_API_URL}/{news_id}",
            json={"telegram_id": call.from_user.id},
            headers={"X-News-Bot-Secret": NEWS_BOT_SECRET},
            timeout=30,
        )
    except requests.RequestException:
        bot.answer_callback_query(call.id, "Server bilan aloqa bo'lmadi.", show_alert=True)
        return

    try:
        result = response.json()
    except ValueError:
        result = {}

    if not response.ok:
        bot.answer_callback_query(
            call.id,
            result.get("error", "Yangilikni o'chirib bo'lmadi."),
            show_alert=True,
        )
        return

    bot.answer_callback_query(call.id, "Yangilik o'chirildi!")
    bot.edit_message_text(
        f"✅ #{news_id}-yangilik muvaffaqiyatli o'chirildi. Mini App'da ham ko'rinmaydi.",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
    )


@bot.callback_query_handler(func=lambda call: call.data == "newsdel_cancel")
def cancel_news_delete(call):
    if call.message is None or call.from_user.id != DIRECTOR_ID or DIRECTOR_ID == 0:
        bot.answer_callback_query(call.id, "Ruxsat berilmagan.", show_alert=True)
        return
    bot.answer_callback_query(call.id, "O'chirish bekor qilindi.")
    bot.edit_message_text(
        "O'chirish bekor qilindi.",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
    )


@bot.message_handler(content_types=["photo"])
def publish_news(message):
    if message.chat.type != "private":
        return

    if not is_director(message):
        bot.reply_to(message, "Yangilik joylash huquqi faqat direktorda mavjud.")
        return

    if not NEWS_BOT_SECRET:
        bot.reply_to(
            message,
            "Yangilik xizmati hali sozlanmagan. Administrator NEWS_BOT_SECRET ni tekshirsin.",
        )
        return

    caption = (message.caption or "").strip()
    if not caption:
        bot.reply_to(message, "Rasmni izohi bilan birga qayta yuboring.")
        return
    if len(caption) > 1024:
        bot.reply_to(message, "Izoh 1024 belgidan oshmasligi kerak.")
        return

    photo_file_id = message.photo[-1].file_id
    payload = {
        "telegram_id": message.from_user.id,
        "photo_file_id": photo_file_id,
        "caption": caption,
    }

    try:
        response = requests.post(
            NEWS_API_URL,
            json=payload,
            headers={"X-News-Bot-Secret": NEWS_BOT_SECRET},
            timeout=30,
        )
        result = response.json()
        if not response.ok:
            bot.reply_to(
                message,
                result.get("error", "Yangilikni saqlashda xatolik yuz berdi."),
            )
            return

        bot.reply_to(
            message,
            f"✅ Yangilik Mini App'ga joylandi!\n🆔 Yangilik raqami: {result.get('id')}",
        )
    except requests.RequestException:
        bot.reply_to(message, "Server bilan aloqa bo‘lmadi. Keyinroq qayta urinib ko‘ring.")
    except ValueError:
        bot.reply_to(message, "Serverdan tushunarsiz javob keldi.")


@bot.message_handler(commands=["book"])
def book_help(message):
    bot.reply_to(
        message,
        "📚 Kutubxonaga kitob taklif qilish uchun PDF faylni botga yuboring.\n\n"
        "Caption / Izoh formatini shunday yozing:\n"
        "Kitob nomi | Muallif | Qisqa tavsif (ixtiyoriy)\n\n"
        "⚠️ Faqat o'zingiz yozgan, erkin tarqatishga ruxsat berilgan yoki muallif/huquq egasi ruxsat bergan PDF fayllarni yuboring. "
        "Yuborish orqali shu talabga rioya qilganingizni tasdiqlaysiz.\n\n"
        "Kitob direktor tekshiruvidan o'tgach, Mini App kutubxonasida ko'rinadi."
    )


@bot.message_handler(commands=["pendingbooks"])
def pending_books(message):
    if message.chat.type != "private" or not is_director(message):
        bot.reply_to(message, "Bu buyruq faqat direktorning shaxsiy chatida ishlaydi.")
        return
    if not NEWS_BOT_SECRET:
        bot.reply_to(message, "NEWS_BOT_SECRET sozlanmagan.")
        return
    try:
        response = requests.get(
            f"{BOOKS_API_URL}/pending",
            params={"telegram_id": message.from_user.id},
            headers={"X-News-Bot-Secret": NEWS_BOT_SECRET},
            timeout=25,
        )
        result = response.json()
        if not response.ok:
            bot.reply_to(message, result.get("error", "Kitoblar ro'yxatini olishda xatolik."))
            return
        books = result.get("books", [])
        if not books:
            bot.reply_to(message, "📚 Tasdiqlashni kutayotgan kitob yo'q.")
            return
        for book in books:
            book_id = int(book["id"])
            title = str(book.get("title", "Nomsiz kitob"))
            author = str(book.get("author", "Muallif ko'rsatilmagan"))
            description = str(book.get("description", ""))
            text_message = f"📘 #{book_id} — {title}\n✍️ {author}"
            if description:
                text_message += f"\n\n{description}"
            text_message += "\n\nKitobni tekshirib, tasdiqlang yoki rad eting."
            markup = types.InlineKeyboardMarkup(row_width=2)
            markup.add(
                types.InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"bookreview:{book_id}:approve"),
                types.InlineKeyboardButton("❌ Rad etish", callback_data=f"bookreview:{book_id}:reject"),
            )
            # Director receives the actual PDF in the private chat for review.
            bot.send_document(
                message.chat.id,
                book["file_id"],
                caption=f"📘 Tekshiruv uchun: #{book_id} — {title}",
            )
            bot.send_message(message.chat.id, text_message, reply_markup=markup)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        bot.reply_to(message, "Kutayotgan kitoblarni olishda xatolik yuz berdi.")


@bot.callback_query_handler(func=lambda call: call.data.startswith("bookreview:"))
def review_book_callback(call):
    if call.message is None or call.message.chat.type != "private":
        bot.answer_callback_query(call.id, "Bu amal shaxsiy chatda bajariladi.", show_alert=True)
        return
    if call.from_user.id != DIRECTOR_ID or DIRECTOR_ID == 0:
        bot.answer_callback_query(call.id, "Ruxsat berilmagan.", show_alert=True)
        return
    if not NEWS_BOT_SECRET:
        bot.answer_callback_query(call.id, "NEWS_BOT_SECRET sozlanmagan.", show_alert=True)
        return
    try:
        _, raw_id, action = call.data.split(":", 2)
        book_id = int(raw_id)
        status = "approved" if action == "approve" else "rejected" if action == "reject" else None
        if not status:
            raise ValueError("invalid action")
    except (ValueError, TypeError):
        bot.answer_callback_query(call.id, "Kitob amali noto'g'ri.", show_alert=True)
        return

    try:
        response = requests.post(
            f"{BOOKS_API_URL}/{book_id}/review",
            json={"telegram_id": call.from_user.id, "status": status},
            headers={"X-News-Bot-Secret": NEWS_BOT_SECRET},
            timeout=25,
        )
        result = response.json()
    except (requests.RequestException, ValueError):
        bot.answer_callback_query(call.id, "Server bilan aloqa bo'lmadi.", show_alert=True)
        return
    if not response.ok:
        bot.answer_callback_query(call.id, result.get("error", "Kitob holatini o'zgartirib bo'lmadi."), show_alert=True)
        return

    label = "✅ Kitob tasdiqlandi va kutubxonaga qo'shildi." if status == "approved" else "❌ Kitob rad etildi."
    bot.answer_callback_query(call.id, "Bajarildi!")
    bot.edit_message_text(
        f"{label}\nKitob raqami: #{book_id}",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
    )



@bot.message_handler(commands=["deletebook"])
def delete_book_command(message):
    """Show all submitted books and let the director choose one to remove."""
    if message.chat.type != "private" or not is_director(message):
        bot.reply_to(message, "Bu buyruq faqat direktorning shaxsiy chatida ishlaydi.")
        return
    if not NEWS_BOT_SECRET:
        bot.reply_to(message, "NEWS_BOT_SECRET sozlanmagan.")
        return

    try:
        response = requests.get(
            f"{BOOKS_API_URL}/manage",
            params={"telegram_id": message.from_user.id},
            headers={"X-News-Bot-Secret": NEWS_BOT_SECRET},
            timeout=25,
        )
        result = response.json()
        if not response.ok:
            bot.reply_to(message, result.get("error", "Kitoblar ro'yxatini olishda xatolik."))
            return

        books = result.get("books", [])
        if not books:
            bot.reply_to(message, "📚 Kutubxonada o'chiriladigan kitob yo'q.")
            return

        status_labels = {
            "approved": "✅ Kutubxonada",
            "pending": "⏳ Tekshiruvda",
            "rejected": "❌ Rad etilgan",
        }
        markup = types.InlineKeyboardMarkup(row_width=1)
        for book in books[:50]:
            book_id = int(book["id"])
            title = " ".join(str(book.get("title", "Nomsiz kitob")).split())
            author = " ".join(str(book.get("author", "")).split())
            label = f"#{book_id} {title}"
            if len(label) > 42:
                label = label[:39] + "..."
            state = status_labels.get(str(book.get("status", "")), str(book.get("status", "")))
            if author:
                state = f"{state} · {author[:16]}"
            markup.add(
                types.InlineKeyboardButton(
                    f"🗑️ {label} ({state})",
                    callback_data=f"bookdel:{book_id}",
                )
            )

        bot.reply_to(
            message,
            "Qaysi kitobni o'chirmoqchisiz? Kitobni ro'yxatdan tanlang:",
            reply_markup=markup,
        )
    except (requests.RequestException, ValueError, KeyError, TypeError):
        bot.reply_to(message, "Kitoblar ro'yxatini olishda xatolik yuz berdi.")


@bot.callback_query_handler(func=lambda call: call.data.startswith("bookdel:"))
def select_book_to_delete(call):
    if call.message is None or call.message.chat.type != "private":
        bot.answer_callback_query(call.id, "Bu amal shaxsiy chatda bajariladi.", show_alert=True)
        return
    if call.from_user.id != DIRECTOR_ID or DIRECTOR_ID == 0:
        bot.answer_callback_query(call.id, "Ruxsat berilmagan.", show_alert=True)
        return

    try:
        book_id = int(call.data.split(":", 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Kitob raqami noto'g'ri.", show_alert=True)
        return

    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🗑️ Ha, o'chirish", callback_data=f"bookdel_confirm:{book_id}"),
        types.InlineKeyboardButton("Bekor qilish", callback_data="bookdel_cancel"),
    )
    bot.answer_callback_query(call.id)
    bot.edit_message_text(
        f"⚠️ #{book_id}-kitobni kutubxona bazasidan butunlay o'chirishni tasdiqlaysizmi? "
        "Bu amalni ortga qaytarib bo'lmaydi.",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=markup,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("bookdel_confirm:"))
def confirm_book_delete(call):
    if call.message is None or call.message.chat.type != "private":
        bot.answer_callback_query(call.id, "Bu amal shaxsiy chatda bajariladi.", show_alert=True)
        return
    if call.from_user.id != DIRECTOR_ID or DIRECTOR_ID == 0:
        bot.answer_callback_query(call.id, "Ruxsat berilmagan.", show_alert=True)
        return
    if not NEWS_BOT_SECRET:
        bot.answer_callback_query(call.id, "NEWS_BOT_SECRET sozlanmagan.", show_alert=True)
        return

    try:
        book_id = int(call.data.split(":", 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Kitob raqami noto'g'ri.", show_alert=True)
        return

    try:
        response = requests.delete(
            f"{BOOKS_API_URL}/{book_id}",
            json={"telegram_id": call.from_user.id},
            headers={"X-News-Bot-Secret": NEWS_BOT_SECRET},
            timeout=25,
        )
        result = response.json()
    except (requests.RequestException, ValueError):
        bot.answer_callback_query(call.id, "Server bilan aloqa bo'lmadi.", show_alert=True)
        return

    if not response.ok:
        bot.answer_callback_query(
            call.id,
            result.get("error", "Kitobni o'chirib bo'lmadi."),
            show_alert=True,
        )
        return

    bot.answer_callback_query(call.id, "Kitob o'chirildi!")
    bot.edit_message_text(
        f"✅ #{book_id}-kitob kutubxona bazasidan o'chirildi. Mini App'da ham ko'rinmaydi.",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
    )


@bot.callback_query_handler(func=lambda call: call.data == "bookdel_cancel")
def cancel_book_delete(call):
    if call.message is None or call.from_user.id != DIRECTOR_ID or DIRECTOR_ID == 0:
        bot.answer_callback_query(call.id, "Ruxsat berilmagan.", show_alert=True)
        return
    bot.answer_callback_query(call.id, "O'chirish bekor qilindi.")
    bot.edit_message_text(
        "O'chirish bekor qilindi.",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
    )


@bot.message_handler(content_types=["document"])
def submit_book_document(message):
    if message.chat.type != "private":
        return
    document = message.document
    if document is None:
        return
    if (document.mime_type or "").lower() != "application/pdf" or not (document.file_name or "").lower().endswith(".pdf"):
        bot.reply_to(message, "📚 Faqat PDF fayl yuboring. Yordam uchun /book buyrug'ini yuboring.")
        return
    if document.file_size is None or document.file_size <= 0 or document.file_size > 19 * 1024 * 1024:
        bot.reply_to(message, "PDF hajmi 19 MB dan oshmasligi kerak.")
        return
    if not NEWS_BOT_SECRET:
        bot.reply_to(message, "Kutubxona xizmati sozlanmagan. Administratorga xabar bering.")
        return

    caption_parts = [part.strip() for part in (message.caption or "").split("|", 2)]
    fallback_title = os.path.splitext(document.file_name or "Kitob.pdf")[0]
    title = caption_parts[0] if caption_parts and caption_parts[0] else fallback_title
    author = caption_parts[1] if len(caption_parts) > 1 and caption_parts[1] else "Muallif ko'rsatilmagan"
    description = caption_parts[2] if len(caption_parts) > 2 else ""

    payload = {
        "telegram_id": message.from_user.id,
        "file_id": document.file_id,
        "file_name": document.file_name or "kitob.pdf",
        "file_size": document.file_size,
        "mime_type": document.mime_type or "application/pdf",
        "title": title,
        "author": author,
        "description": description,
    }
    try:
        response = requests.post(
            BOOKS_API_URL,
            json=payload,
            headers={"X-News-Bot-Secret": NEWS_BOT_SECRET},
            timeout=30,
        )
        result = response.json()
        if not response.ok:
            bot.reply_to(message, result.get("error", "Kitobni yuborishda xatolik."))
            return
        book_id = int(result.get("id", 0))
        notifications = notify_director_about_book(
            message, book_id, title, author, description, document.file_id
        )
        group_note = (
            "✅ Yopiq guruhga xabar yuborildi."
            if notifications["group"]
            else "⚠️ Yopiq guruhga xabar yuborilmadi. Bot guruhga qo‘shilgani va GROUP_ID ni tekshiring."
        )
        director_note = (
            "✅ Direktorga shaxsiy tekshiruv xabari yuborildi."
            if notifications["director"]
            else "⚠️ Direktorga shaxsiy xabar yuborilmadi. Direktor botga shaxsiy chatda /start yuborganini va DIRECTOR_ID ni tekshiring."
        )
        student_note = (
            f"{group_note}\n{director_note}\n"
            "Tasdiqlangandan keyin kitob Kutubxonada ko‘rinadi."
        )
        bot.reply_to(
            message,
            f"📚 Kitob qabul qilindi!\n🆔 Raqami: #{book_id}\n\n{student_note}"
        )
    except requests.RequestException:
        bot.reply_to(message, "Server bilan aloqa bo'lmadi. Keyinroq qayta urinib ko'ring.")
    except ValueError:
        bot.reply_to(message, "Serverdan tushunarsiz javob keldi.")


print("Islamic Lyceum bot ishga tushdi!")
bot.infinity_polling(skip_pending=True)
