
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


class GeminiTemporaryError(Exception):
    pass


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
Ти — автор українського Telegram-каналу про Counter-Strike 2.

Твоє завдання — перетворити новину на короткий, цікавий допис для гравців CS2.

ТЕМИ, ЯКІ НАС ЦІКАВЛЯТЬ:
- Оновлення CS2, патчі, зміни та нові функції гри.
- Цікаві моменти з кіберспорту, турнірів і матчів.
- Переходи гравців, зміни складів і тренерів.
- Новини команд, гравців та професійної сцени.
- Цікаві факти, ігрові фішки та події навколо Counter-Strike.

ВИМОГИ ДО ТЕКСТУ:
- Пиши тільки українською мовою.
- Орієнтуйся на 2–4 речення.
- Бажана довжина — 150–400 символів, якщо інформації достатньо.
- Пиши живо, цікаво та зрозуміло, без канцеляризмів.
- Пояснюй, що сталося і чим це цікаво гравцям.
- Зберігай імена гравців, команди та назви турнірів.
- Не вигадуй фактів, дат, результатів або цитат.
- Не додавай посилань, сайтів і джерел.
- Додай 1–3 доречні емодзі.
- Не розтягуй коротку новину заради довжини.
- Якщо матеріал не стосується CS2 або інформації недостатньо, поверни SKIP.
- Поверни тільки готовий текст без заголовків на кшталт "Ось новина".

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
            "temperature": 0.45,
            "maxOutputTokens": 350,
        },
    }

    for attempt in range(2):
        try:
            print(f"Запит Gemini: спроба {attempt + 1}/2")

            response = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_API_KEY},
                json=payload,
                timeout=(15, 30),
            )

            if response.status_code in (429, 503):
                raise GeminiTemporaryError(
                    f"Gemini повернув помилку HTTP {response.status_code}"
                )

            response.raise_for_status()

            data = response.json()
            candidates = data.get("candidates", [])

            if not candidates:
                print("Gemini не повернув текст.")
                return None

            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(
                part.get("text", "") for part in parts
            ).strip()

            if not text or text.upper() == "SKIP":
                return None

            text = re.sub(
                r"https?://\S+|www\.\S+",
                "",
                text
            )
            text = re.sub(r"\s+", " ", text).strip()

            if len(text) < 100:
                print("Відповідь надто коротка. Пропускаю новину.")
                return None

            return text[:400]

        except GeminiTemporaryError:
            raise

        except requests.exceptions.Timeout as exc:
            print(f"Gemini не відповів вчасно: {exc}")

            if attempt == 1:
                raise GeminiTemporaryError(
                    "Gemini двічі не відповів вчасно."
                ) from exc

            print("Повторна спроба через 5 секунд.")
            time.sleep(5)

        except requests.exceptions.RequestException as exc:
            raise GeminiTemporaryError(
                f"Помилка з'єднання з Gemini: {exc}"
            ) from exc

    raise GeminiTemporaryError("Gemini тимчасово недоступний.")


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

        try:
            ai_text = write_with_ai(item)

        except GeminiTemporaryError as exc:
            print(f"Gemini тимчасово недоступний: {exc}")
            print("Зупиняю роботу. Новина залишиться для наступного запуску.")
            return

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
