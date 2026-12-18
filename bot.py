
import os
import re
import time
import html
import sqlite3
import logging
from datetime import datetime, timedelta, timezone

import requests
import feedparser


# =========================
# НАЛАШТУВАННЯ
# =========================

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
MAX_POSTS_PER_RUN = 4

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)


# =========================
# БАЗА ДАНИХ
# =========================

def init_database():
    os.makedirs("data", exist_ok=True)

    with sqlite3.connect(DATABASE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posted (
                url TEXT PRIMARY KEY,
                posted_at TEXT NOT NULL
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
            "INSERT OR IGNORE INTO posted (url, posted_at) VALUES (?, ?)",
            (url, datetime.now(timezone.utc).isoformat())
        )
        conn.commit()


# =========================
# ОТРИМАННЯ НОВИН
# =========================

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

                # Видаляємо HTML із короткого опису.
                summary = re.sub(r"<[^>]+>", " ", summary)
                summary = html.unescape(summary)
                summary = re.sub(r"\s+", " ", summary).strip()

                items.append({
                    "title": title,
                    "summary": summary[:3500],
                    "url": url,
                })

        except Exception as error:
            logging.warning(
                "Не вдалося прочитати RSS %s: %s",
                feed_url,
                error
            )

    # Спочатку обробляємо новіші матеріали.
    return items[:]


# =========================
# СТВОРЕННЯ УКРАЇНСЬКОГО ТЕКСТУ
# =========================

class GeminiTemporaryError(Exception):
    pass


def clean_ai_text(text):
    text = text.strip()

    # Прибираємо Markdown-заголовки та зайві позначки.
    text = re.sub(r"^```.*?\n", "", text)
    text = text.replace("```", "")
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*(.*?)\*(?!\*)", r"\1", text)

    # Не дозволяємо моделі залишати посилання.
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def write_with_ai(item):
    prompt = f"""
Ти — професійний український редактор новин про Counter-Strike 2.

Твоє завдання — написати готову публікацію для українського Telegram-каналу.

МАТЕРІАЛ:
Заголовок: {item["title"]}

Опис із джерела:
{item["summary"]}

ГОЛОВНІ ПРАВИЛА:

1. Пиши тільки природною, грамотною українською мовою.
2. Не перекладай англійські фрази дослівно, якщо вони звучать неприродно.
3. Пояснюй новину простими словами, щоб її зрозумів звичайний гравець CS2.
4. Не вигадуй подій, цифр, дат, результатів матчів, імен або подробиць.
5. Якщо інформації мало — не додумуй її. Краще напиши коротше.
6. Не роби публікацію лише з одного заголовка.
7. Поясни, що сталося і чому це може бути цікаво гравцям.
8. Якщо це технічна новина або зміни в грі — поясни їх зрозуміло.
9. Якщо це новина про турнір, команду чи гравця — не плутай імена та результати.
10. Не додавай вигаданих цитат і власних припущень.

СТИЛЬ ПУБЛІКАЦІЇ:

- Почни з короткого, зрозумілого заголовка з доречним емодзі.
- Далі напиши 2–4 невеликі абзаци.
- За потреби додай блок "📌 Що це означає?" з коротким поясненням.
- Використовуй 2–5 доречних емодзі на всю публікацію.
- Залишай порожній рядок між абзацами.
- Не використовуй складні конструкції та канцеляризми.
- Не додавай посилання.
- Не додавай фрази "ось ваша новина" або коментарі від себе.

Обсяг: приблизно 80–140 слів, якщо матеріалу достатньо.
Якщо фактів мало — краще 40–70 слів, ніж вигадувати.

Поверни тільки готовий текст публікації українською мовою.
"""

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
            "temperature": 0.35,
            "maxOutputTokens": 700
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

            result = clean_ai_text(result)

            if len(result) < 100:
                raise ValueError("Відповідь Gemini занадто коротка.")

            if len(result) > 3500:
                result = result[:3450].rsplit(" ", 1)[0] + "…"

            return result

        except GeminiTemporaryError:
            logging.warning(
                "Gemini тимчасово недоступний. Спроба %s із 3.",
                attempt + 1
            )

        except requests.exceptions.Timeout:
            logging.warning(
                "Перевищено час очікування Gemini. Спроба %s із 3.",
                attempt + 1
            )

        except Exception as error:
            logging.error("Помилка Gemini: %s", error)
            raise

        if attempt < 2:
            time.sleep(8 * (attempt + 1))

    raise GeminiTemporaryError(
        "Gemini не відповів після трьох спроб."
    )


# =========================
# ПУБЛІКАЦІЯ В TELEGRAM
# =========================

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
            f"Telegram не прийняв повідомлення: {result}"
        )

    logging.info("Успішно опубліковано в Telegram.")


# =========================
# ГОЛОВНА ФУНКЦІЯ
# =========================

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задано BOT_TOKEN.")

    if not CHAT_ID:
        raise RuntimeError("Не задано CHAT_ID.")

    if not GEMINI_API_KEY:
        raise RuntimeError("Не задано GEMINI_API_KEY.")

    init_database()

    logging.info("Бот запущено. Перевіряємо новини CS2.")

    items = get_recent_items()

    if not items:
        logging.info("Нових відповідних новин для публікації немає.")
        return

    published_count = 0

    for item in items:
        if published_count >= MAX_POSTS_PER_RUN:
            break

        logging.info("Обробляємо: %s", item["title"])

        try:
            news_text = write_with_ai(item)

            if not news_text:
                logging.warning("Порожній текст. Новину пропущено.")
                continue

            send_telegram(news_text)

            # Запам'ятовуємо тільки після успішної публікації.
            remember_post(item["url"])

            published_count += 1

            logging.info(
                "Новину опубліковано: %s",
                item["title"]
            )

            time.sleep(3)

        except GeminiTemporaryError as error:
            logging.error("%s Новину не позначено як опубліковану.", error)
            break

        except Exception as error:
            logging.exception("Не вдалося опублікувати новину: %s", error)

    logging.info(
        "Роботу завершено. Опубліковано новин: %s",
        published_count
    )


if __name__ == "__main__":
    main()
