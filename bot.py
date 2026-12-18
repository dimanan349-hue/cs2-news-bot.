
import os
import re
import time
import html
import sqlite3
import logging
import random
from datetime import datetime, timedelta, timezone

import requests
import feedparser


# =====================================
# НАЛАШТУВАННЯ
# =====================================

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

DATABASE = "data/posted.sqlite3"

RSS_FEEDS = [
    "https://www.hltv.org/rss/news",
    "https://store.steampowered.com/feeds/news/app/730/?cc=us&l=english",
]

DAYS_BACK = 14
MAX_POSTS_PER_RUN = 1

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)


# =====================================
# ТЕМИ ДЛЯ ЦІКАВИХ ПУБЛІКАЦІЙ
# =====================================

TOPICS = [
    "Як правильно використовувати димові гранати в CS2",
    "П'ять помилок, які заважають вигравати перестрілки",
    "Як навчитися краще контролювати віддачу зброї",
    "Як правильно користуватися флешками",
    "Чому не варто бігати по карті без зупинки",
    "Як правильно займати позиції на карті Mirage",
    "Корисні поради для гри на Dust2",
    "Як навчитися краще слухати кроки суперників",
    "Чому командна робота важливіша за особисту статистику",
    "Як правильно проводити тренування перед матчем",
    "Що таке prefire і як його тренувати",
    "Як правильно використовувати молотов",
    "Як не програвати раунди через поспішні рішення",
    "Як працює економіка в CS2",
    "Як правильно вибирати позицію для захисту",
    "Чому важливо перевіряти кути перед виходом",
    "Як покращити точність стрільби",
    "Що потрібно знати про перехресний приціл",
    "Як правильно грати в меншості",
    "Як використовувати звукову інформацію на свою користь",
    "Цікаві особливості карт у Counter-Strike 2",
    "Як правильно розподіляти гроші команди",
    "Чому важливо не перезаряджати зброю в невідповідний момент",
    "Як покращити прийняття рішень під час матчу",
]


# =====================================
# БАЗА ДАНИХ
# =====================================

def init_database():
    os.makedirs("data", exist_ok=True)

    with sqlite3.connect(DATABASE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posted (
                url TEXT PRIMARY KEY,
                posted_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS used_topics (
                topic TEXT PRIMARY KEY,
                used_at TEXT NOT NULL
            )
        """)

        conn.commit()


def already_posted(url):
    with sqlite3.connect(DATABASE) as conn:
        result = conn.execute(
            "SELECT 1 FROM posted WHERE url = ?",
            (url,)
        ).fetchone()

    return result is not None


def remember_post(url):
    with sqlite3.connect(DATABASE) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO posted VALUES (?, ?)",
            (url, datetime.now(timezone.utc).isoformat())
        )
        conn.commit()


def get_used_topics():
    with sqlite3.connect(DATABASE) as conn:
        rows = conn.execute(
            "SELECT topic FROM used_topics"
        ).fetchall()

    return {row[0] for row in rows}


def remember_topic(topic):
    with sqlite3.connect(DATABASE) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO used_topics VALUES (?, ?)",
            (topic, datetime.now(timezone.utc).isoformat())
        )
        conn.commit()


# =====================================
# ОТРИМАННЯ НОВИН
# =====================================

def get_recent_items():
    items = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS_BACK)

    for feed_url in RSS_FEEDS:
        try:
            response = requests.get(
                feed_url,
                timeout=25,
                headers={"User-Agent": "CS2NewsBot/1.0"}
            )
            response.raise_for_status()

            feed = feedparser.parse(response.content)

            for entry in feed.entries:
                url = entry.get("link", "").strip()
                title = entry.get("title", "").strip()
                summary = entry.get("summary", "").strip()

                if not url or not title:
                    continue

                if already_posted(url):
                    continue

                published = None

                if entry.get("published_parsed"):
                    published = datetime.fromtimestamp(
                        time.mktime(entry.published_parsed),
                        tz=timezone.utc
                    )
                elif entry.get("updated_parsed"):
                    published = datetime.fromtimestamp(
                        time.mktime(entry.updated_parsed),
                        tz=timezone.utc
                    )

                if published and published < cutoff:
                    continue

                summary = re.sub(r"<[^>]+>", " ", summary)
                summary = html.unescape(summary)
                summary = re.sub(r"\s+", " ", summary).strip()

                items.append({
                    "title": title,
                    "summary": summary[:3500],
                    "url": url,
                })

        except Exception as error:
            logging.warning("Помилка RSS: %s", error)

    return items


# =====================================
# GEMINI
# =====================================

class GeminiTemporaryError(Exception):
    pass


def clean_text(text):
    text = text.strip()
    text = text.replace("```", "")
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def generate_with_gemini(prompt):
    api_url = (
        f"https://generativelanguage.googleapis.com/v1beta/"
        f"models/{GEMINI_MODEL}:generateContent"
    )

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY,
    }

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "maxOutputTokens": 900
        }
    }

    for attempt in range(3):
        try:
            response = requests.post(
                api_url,
                headers=headers,
                json=payload,
                timeout=(20, 60)
            )

            if response.status_code in (429, 500, 502, 503, 504):
                raise GeminiTemporaryError(
                    f"Тимчасова помилка Gemini: {response.status_code}"
                )

            response.raise_for_status()

            data = response.json()
            candidates = data.get("candidates", [])

            if not candidates:
                raise ValueError("Gemini не повернув текст.")

            parts = candidates[0].get("content", {}).get("parts", [])

            result = "".join(
                part.get("text", "")
                for part in parts
            )

            result = clean_text(result)

            if len(result) < 180:
                raise ValueError("Текст занадто короткий.")

            if len(result) > 3500:
                result = result[:3450].rsplit(" ", 1)[0] + "…"

            return result

        except GeminiTemporaryError:
            logging.warning("Gemini тимчасово недоступний.")

        except requests.exceptions.Timeout:
            logging.warning("Час очікування Gemini вичерпано.")

        if attempt < 2:
            time.sleep(8 * (attempt + 1))

    raise GeminiTemporaryError("Gemini не відповів після трьох спроб.")


# =====================================
# СТВОРЕННЯ НОВИНИ
# =====================================

def create_news_post(item):
    prompt = f"""
Ти професійний український редактор новин Counter-Strike 2.

Напиши якісну публікацію для Telegram.

Заголовок джерела:
{item["title"]}

Інформація з джерела:
{item["summary"]}

Правила:
- Тільки грамотна, природна українська мова.
- Не перекладай англійські фрази дослівно.
- Пояснюй новину простими словами.
- Не вигадуй фактів, дат, результатів або цитат.
- Якщо інформації мало, не додумуй подробиць.
- Не пиши лише заголовок.
- Поясни, що сталося і чому це цікаво гравцям.
- Не додавай посилань.

Оформлення:
🔥 Короткий зрозумілий заголовок

2–4 невеликі абзаци.

📌 Що це означає?
Коротке пояснення, якщо воно доречне.

Доречно використовуй 2–5 емодзі.
Залишай порожні рядки між абзацами.
Обсяг приблизно 80–140 слів, якщо вистачає інформації.

Поверни тільки готовий допис.
"""

    return generate_with_gemini(prompt)


# =====================================
# СТВОРЕННЯ ЦІКАВОГО МАТЕРІАЛУ
# =====================================

def choose_topic():
    used = get_used_topics()
    available = [
        topic for topic in TOPICS
        if topic not in used
    ]

    if not available:
        with sqlite3.connect(DATABASE) as conn:
            conn.execute("DELETE FROM used_topics")
            conn.commit()

        available = TOPICS[:]

    return random.choice(available)


def create_interesting_post():
    topic = choose_topic()

    prompt = f"""
Ти досвідчений тренер і редактор українського Telegram-каналу про CS2.

Створи корисну, цікаву та грамотну публікацію на тему:

{topic}

Вимоги:
1. Пиши природною українською, зрозуміло для звичайного гравця.
2. Не вигадуй конкретних налаштувань, команд, назв позицій або механік.
3. Якщо не впевнений у точному факті — не стверджуй його.
4. Не вигадуй професійних гравців, турнірів, статистики та цитат.
5. Дай 3–5 практичних порад, якщо тема це дозволяє.
6. Поясни, як застосувати пораду у справжньому матчі.
7. Не повторюй одну думку різними словами.
8. Не пиши загальних фраз заради обсягу.
9. Не додавай посилань.
10. Не вигадуй, що порада гарантовано підвищить рейтинг.

Красиве оформлення:

🎯 Зрозумілий заголовок

Короткий вступ, який зацікавить читача.

📌 Що варто робити?
Кілька конкретних порад списком.

💡 Корисна порада:
Практичне пояснення.

🔥 Коротке завершення.

Використовуй 3–6 доречних емодзі.
Роби абзаци короткими.
Обсяг 100–160 слів.

Поверни тільки готовий допис українською мовою.
"""

    post = generate_with_gemini(prompt)

    return topic, post


# =====================================
# TELEGRAM
# =====================================

def send_telegram(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    message = "🔥 CS2 NEWS\n\n" + text

    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message,
            "disable_web_page_preview": True
        },
        timeout=30
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            f"Telegram відхилив повідомлення: {result}"
        )

    logging.info("Повідомлення успішно надіслано в Telegram.")


# =====================================
# ГОЛОВНА ФУНКЦІЯ
# =====================================

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задано BOT_TOKEN.")

    if not CHAT_ID:
        raise RuntimeError("Не задано CHAT_ID.")

    if not GEMINI_API_KEY:
        raise RuntimeError("Не задано GEMINI_API_KEY.")

    init_database()

    logging.info("CS2 NEWS BOT запущено.")

    items = get_recent_items()

    if items:
        item = items[0]

        logging.info("Знайдено новину: %s", item["title"])

        try:
            post = create_news_post(item)
            send_telegram(post)

            remember_post(item["url"])

            logging.info("Новину успішно опубліковано.")
            return

        except GeminiTemporaryError:
            logging.exception("Gemini недоступний. Новину не втрачено.")
            raise

        except Exception:
            logging.exception("Помилка під час публікації новини.")
            raise

    logging.info("Новин немає. Створюємо цікавий матеріал про CS2.")

    topic, post = create_interesting_post()

    send_telegram(post)

    remember_topic(topic)

    logging.info("Цікавий матеріал опубліковано: %s", topic)


if __name__ == "__main__":
    main()
