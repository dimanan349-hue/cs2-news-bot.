
import os
import re
import html
import sqlite3
from datetime import datetime, timezone, timedelta

import feedparser
import requests

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

FEEDS = [
    "https://www.hltv.org/rss/news",
    "https://store.steampowered.com/feeds/news/app/730/?cc=us&l=english",
]
DB_PATH = "data/posted.sqlite3"


def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def get_recent_items():
    items = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=4)

    for feed_url in FEEDS:
        try:
            response = requests.get(
                feed_url,
                headers={"User-Agent": "CS2NewsBot/1.0"},
                timeout=25,
            )
            response.raise_for_status()
            feed = feedparser.parse(response.content)

            for entry in feed.entries:
                link = (entry.get("link") or "").strip()
                title = clean_text(entry.get("title"))
                summary = clean_text(
                    entry.get("summary") or entry.get("description")
                )

                if not link or not title:
                    continue

                published = None
                parsed = entry.get("published_parsed") or entry.get("updated_parsed")
                if parsed:
                    published = datetime(*parsed[:6], tzinfo=timezone.utc)

                if published and published < cutoff:
                    continue

                items.append({
                    "title": title,
                    "summary": summary[:1800],
                    "link": link,
                    "published": published or datetime.now(timezone.utc),
                })

        except Exception as exc:
            print(f"Помилка RSS: {exc}")

    items.sort(key=lambda item: item["published"], reverse=True)
    return items


def init_db():
    os.makedirs("data", exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posted (
                url TEXT PRIMARY KEY,
                posted_at TEXT NOT NULL
            )
        """)


def was_posted(url):
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute(
            "SELECT 1 FROM posted WHERE url = ?", (url,)
        ).fetchone() is not None


def remember_post(url):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO posted(url, posted_at) VALUES (?, ?)",
            (url, datetime.now(timezone.utc).isoformat()),
        )


def write_with_ai(item):
    prompt = f"""
Ти — редактор професійного українського Telegram-каналу про CS2.

Створи коротку, цікаву та зрозумілу новину для гравців Counter-Strike 2.

ОБОВ'ЯЗКОВІ ПРАВИЛА:
- Тільки українська мова.
- Максимум 400 символів разом із пробілами.
- 1–3 короткі речення.
- Пиши тільки факти з наданої інформації.
- Не вигадуй оновлень, дат, результатів чи подробиць.
- Не додавай посилань, URL, назв сайтів або джерел.
- Не додавай хештегів.
- Не пиши вступів типу "Ось новина".
- Додай 1–2 доречні емодзі.
- Якщо новина не стосується CS2 або кіберспорту, поверни тільки слово SKIP.
- Поверни виключно готовий текст.

Заголовок: {item['title']}
Опис: {item['summary'] or 'Опис відсутній'}
"""

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/"
        f"models/{GEMINI_MODEL}:generateContent"
    )

    response = requests.post(
        url,
        headers={"x-goog-api-key": GEMINI_API_KEY},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.35,
                "maxOutputTokens": 180,
            },
        },
        timeout=45,
    )

    response.raise_for_status()
    data = response.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"].strip()

    if not text or text == "SKIP":
        return None

    # Прибираємо випадкові посилання та зайві переноси
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()

    return text[:400]


def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message,
            "disable_web_page_preview": True,
        },
        timeout=25,
    )

    response.raise_for_status()

    if not response.json().get("ok"):
        raise RuntimeError("Помилка відправлення в Telegram")


def main():
    init_db()
    items = get_recent_items()

    for item in items:
        if was_posted(item["link"]):
            continue

        ai_text = write_with_ai(item)

        if not ai_text:
            remember_post(item["link"])
            continue

        message = "🔥 CS2 NEWS\n\n" + ai_text

        send_telegram(message)
        remember_post(item["link"])

        print(f"Опубліковано: {item['title']}")
        return

    print("Нових відповідних новин немає.")


if __name__ == "__main__":
    main()
