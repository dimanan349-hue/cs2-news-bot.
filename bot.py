
import os
import re
import html
import sqlite3
import time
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
                timeout=(15, 40),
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
                parsed = (
                    entry.get("published_parsed")
                    or entry.get("updated_parsed")
                )

                if parsed:
                    published = datetime(
                        *parsed[:6],
                        tzinfo=timezone.utc
                    )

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

    items.sort(
        key=lambda item: item["published"],
        reverse=True
    )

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
        row = conn.execute(
            "SELECT 1 FROM posted WHERE url = ?",
            (url,)
        ).fetchone()

        return row is not None


def remember_post(url):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO posted(url, posted_at)
            VALUES (?, ?)
            """,
            (url, datetime.now(timezone.utc).isoformat())
        )



def write_with_ai(item):
    prompt = f"""
Ти — професійний журналіст українського Telegram-каналу
про Counter-Strike 2.

Твоє завдання — написати повноцінну, цікаву новину,
а не просто перекласти заголовок.

ВИМОГИ:
- Виключно українська мова.
- Приблизно 200–400 символів.
- 2–4 змістовні речення.
- Поясни, що саме сталося.
- Розкажи, чому ця новина важлива або цікава гравцям.
- Збережи імена гравців, команд і турнірів.
- Не вигадуй фактів, дат, результатів та цитат.
- Не додавай посилань, сайтів і джерел.
- Не додавай хештегів.
- Використовуй 1–3 доречні емодзі.
- Не починай із фрази "Ось новина".
- Поверни тільки готовий допис.

Якщо в матеріалі недостатньо інформації для повноцінної
новини, поверни тільки SKIP.

ЗАГОЛОВОК:
{item['title']}

ОПИС:
{item['summary'] or 'Опис відсутній'}
"""

    url = (
        "https://generativelanguage.googleapis.com/v1beta/"
        f"models/{GEMINI_MODEL}:generateContent"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.55,
            "maxOutputTokens": 400,
        },
    }

    for attempt in range(3):
        try:
            print(f"Генерація новини: спроба {attempt + 1}/3")

            response = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_API_KEY},
                json=payload,
                timeout=(15, 120),
            )
            response.raise_for_status()

            data = response.json()
            candidates = data.get("candidates", [])

            if not candidates:
                raise RuntimeError("Gemini не повернув новину")

            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(
                part.get("text", "") for part in parts
            ).strip()

            if not text or text.upper() == "SKIP":
                return None

            text = re.sub(r"https?://\S+|www\.\S+", "", text)
            text = re.sub(r"\s+", " ", text).strip()

            # Не публікуємо уривки замість повноцінної новини
            if len(text) < 120:
                print(f"Занадто коротка відповідь Gemini: {text}")
                if attempt < 2:
                    time.sleep(4)
                    continue
                return None

            return text[:400]

        except requests.exceptions.RequestException as exc:
            print(f"Помилка Gemini: {exc}")

            if attempt == 2:
                raise

            time.sleep(5)

    return None


    # До трьох спроб звернення до Gemini
    for attempt in range(3):
        try:
            print(f"Запит до Gemini. Спроба {attempt + 1}/3")

            response = requests.post(
                url,
                headers={
                    "x-goog-api-key": GEMINI_API_KEY
                },
                json=payload,
                timeout=(15, 120),
            )

            response.raise_for_status()
            break

        except requests.exceptions.RequestException as exc:
            print(
                f"Gemini не відповів. "
                f"Спроба {attempt + 1}/3: {exc}"
            )

            if attempt == 2:
                raise

            time.sleep(5)

    data = response.json()

    candidates = data.get("candidates", [])

    if not candidates:
        raise RuntimeError(
            f"Gemini не повернув результат: {data}"
        )

    parts = candidates[0].get("content", {}).get("parts", [])

    text = "".join(
        part.get("text", "") for part in parts
    ).strip()

    if not text or text.upper() == "SKIP":
        return None

    # Прибираємо посилання
    text = re.sub(
        r"https?://\S+|www\.\S+",
        "",
        text
    )

    # Прибираємо зайві пробіли
    text = re.sub(r"\s+", " ", text).strip()

    if not text:
        return None

    return text[:400]


def send_telegram(message):
    url = (
        f"https://api.telegram.org/bot"
        f"{BOT_TOKEN}/sendMessage"
    )

    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message,
            "disable_web_page_preview": True,
        },
        timeout=(15, 40),
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            f"Помилка Telegram: {result}"
        )


def main():
    init_db()

    print("Бот CS2 NEWS запущений.")

    items = get_recent_items()

    if not items:
        print("Нових матеріалів не знайдено.")
        return

    for item in items:

        if was_posted(item["link"]):
            continue

        print(f"Обробляю новину: {item['title']}")

        ai_text = write_with_ai(item)

        if not ai_text:
            remember_post(item["link"])
            print("Новина пропущена.")
            continue

        message = "🔥 CS2 NEWS\n\n" + ai_text

        send_telegram(message)

        remember_post(item["link"])

        print(f"Успішно опубліковано: {item['title']}")

        return

    print("Нових відповідних новин для публікації немає.")


if __name__ == "__main__":
    main()
