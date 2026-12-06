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


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False,
    )
