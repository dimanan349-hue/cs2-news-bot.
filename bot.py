        post = create_news_post(item)

        if post:
            send_telegram(post)

            # Фіксуємо денну публікацію лише після успішного надсилання.
            remember_daily_post()

            # Позначаємо новину тільки після успішного надсилання.
            remember_post(item["url"])

            logging.info("Українську новину успішно опубліковано.")
            return

        logging.warning(
            "Новину не вдалося підготувати українською. "
            "Переходимо до навчальної публікації."
        )

    else:
        logging.info(
            "Свіжих новин немає. Створюємо матеріал про CS2."
        )

    topic, post = create_interesting_post()

    send_telegram(post)

    remember_daily_post()
    remember_topic(topic)

    logging.info(
        "Український матеріал опубліковано: %s",
        topic
    )


if __name__ == "__main__":
    main()
