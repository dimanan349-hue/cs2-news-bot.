# =====================================
# ГОЛОВНА ФУНКЦІЯ
# =====================================

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задано BOT_TOKEN.")

    if not CHAT_ID:
        raise RuntimeError("Не задано CHAT_ID.")

    init_database()

    # Часова зона України
    kyiv_now = datetime.now(KYIV_TIMEZONE)

    # Публікуємо тільки між 12:00 та 12:59 за Києвом.
    # GitHub Actions повинен запускати перевірку щогодини.
    if kyiv_now.hour != 12:
        logging.info(
            "Зараз %s за Києвом. Час публікації — 12:00.",
            kyiv_now.strftime("%H:%M")
        )
        return

    # Захист від повторної публікації за день
    if already_posted_today():
        logging.info(
            "Сьогоднішній допис уже опубліковано. Повтор пропущено."
        )
        return

    logging.info(
        "CS2 NEWS BOT запущено. Час за Києвом: %s",
        kyiv_now.strftime("%Y-%m-%d %H:%M")
    )

    # Якщо Gemini недоступний, бот використає резервні матеріали.
    if not GEMINI_API_KEY:
        logging.warning(
            "GEMINI_API_KEY відсутній. "
            "Використовуватимуться резервні матеріали."
        )

    try:
        items = get_recent_items()

        # Спочатку пробуємо опублікувати свіжу новину
        if items:
            item = items[0]

            logging.info("Знайдено новину: %s", item["title"])

            post = create_news_post(item)

            if post:
                send_telegram(post)

                # Записуємо публікацію тільки після успішного надсилання
                remember_daily_post()
                remember_post(item["url"])

                logging.info("Новину успішно опубліковано.")
                return

            logging.warning(
                "Не вдалося створити новину. "
                "Переходимо до навчального матеріалу."
            )
        else:
            logging.info(
                "Свіжих новин немає. Готуємо навчальний матеріал."
            )

        # Резервна публікація про CS2
        topic, post = create_interesting_post()

        send_telegram(post)

        remember_daily_post()
        remember_topic(topic)

        logging.info(
            "Навчальну публікацію успішно надіслано: %s",
            topic
        )

    except Exception:
        logging.exception(
            "ПОМИЛКА: не вдалося виконати публікацію."
        )
        raise


if __name__ == "__main__":
    main()
