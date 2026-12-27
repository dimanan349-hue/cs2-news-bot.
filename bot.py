import os
import re
import time
import html
import sqlite3
import logging
import random
import calendar
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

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
KYIV_TIMEZONE = ZoneInfo("Europe/Kyiv")

DAYS_BACK = 3

RSS_FEEDS = [
    "https://www.hltv.org/rss/news",
    "https://store.steampowered.com/feeds/news/app/730/?cc=us&l=english",
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)


# =====================================
# ТЕМИ НАВЧАЛЬНИХ ПУБЛІКАЦІЙ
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
    "Чому важливо не перезаряджати зброю невчасно",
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

        conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_posts (
                post_date TEXT PRIMARY KEY,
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
            "INSERT OR IGNORE INTO posted VALUES (?, ?)",
            (url, datetime.now(timezone.utc).isoformat())
        )
        conn.commit()


def already_posted_today():
    today = datetime.now(KYIV_TIMEZONE).date().isoformat()

    with sqlite3.connect(DATABASE) as conn:
        result = conn.execute(
            "SELECT 1 FROM daily_posts WHERE post_date = ?",
            (today,)
        ).fetchone()

    return result is not None


def remember_daily_post():
    now = datetime.now(KYIV_TIMEZONE)

    with sqlite3.connect(DATABASE) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO daily_posts VALUES (?, ?)",
            (now.date().isoformat(), now.isoformat())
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
# ПЕРЕВІРКА УКРАЇНСЬКОЇ МОВИ
# =====================================

def is_ukrainian_text(text):
    letters = re.findall(
        r"[A-Za-zА-Яа-яІіЇїЄєҐґ]",
        text
    )

    cyrillic = re.findall(
        r"[А-Яа-яІіЇїЄєҐґ]",
        text
    )

    if len(letters) < 60 or len(cyrillic) < 60:
        return False

    return len(cyrillic) / len(letters) >= 0.35


# =====================================
# ОЧИЩЕННЯ ТЕКСТУ
# =====================================

def clean_text(text):
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("```", "")
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


# =====================================
# ОТРИМАННЯ НОВИН RSS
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
                        calendar.timegm(entry.published_parsed),
                        tz=timezone.utc
                    )

                elif entry.get("updated_parsed"):
                    published = datetime.fromtimestamp(
                        calendar.timegm(entry.updated_parsed),
                        tz=timezone.utc
                    )

                if published and published < cutoff:
                    continue

                items.append({
                    "title": title,
                    "summary": clean_text(summary)[:3500],
                    "url": url,
                    "published": published
                })

        except Exception as error:
            logging.warning("Помилка RSS: %s", error)

    items.sort(
        key=lambda item: item["published"] or datetime.min.replace(
            tzinfo=timezone.utc
        ),
        reverse=True
    )

    return items


# =====================================
# GEMINI
# =====================================

class GeminiTemporaryError(Exception):
    pass


class GeminiPermanentError(Exception):
    pass


def generate_with_gemini(prompt):
    if not GEMINI_API_KEY:
        raise GeminiPermanentError("Не задано GEMINI_API_KEY.")

    api_url = (
        "https://generativelanguage.googleapis.com/v1beta/"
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
            "maxOutputTokens": 1200
        }
    }

    for attempt in range(3):
        try:
            response = requests.post(
                api_url,
                headers=headers,
                json=payload,
                timeout=(20, 90)
            )

            if response.status_code in (429, 500, 502, 503, 504):
                raise GeminiTemporaryError(
                    f"Тимчасова помилка Gemini HTTP {response.status_code}"
                )

            if response.status_code >= 400:
                raise GeminiPermanentError(
                    f"Помилка Gemini HTTP {response.status_code}: "
                    f"{response.text[:500]}"
                )

            data = response.json()
            candidates = data.get("candidates", [])

            if not candidates:
                raise GeminiTemporaryError(
                    "Gemini не повернув текст."
                )

            parts = candidates[0].get(
                "content", {}
            ).get("parts", [])

            result = "".join(
                part.get("text", "")
                for part in parts
            )

            result = clean_text(result)

            if len(result) < 100:
                raise GeminiTemporaryError(
                    "Gemini повернув занадто короткий текст."
                )

            if len(result) > 3500:
                result = result[:3450].rsplit(" ", 1)[0] + "…"

            return result

        except GeminiPermanentError:
            raise

        except (
            GeminiTemporaryError,
            requests.exceptions.RequestException,
            ValueError,
            KeyError
        ) as error:
            logging.warning(
                "Помилка Gemini, спроба %s/3: %s",
                attempt + 1,
                error
            )

            if attempt < 2:
                time.sleep(10 * (attempt + 1))

    raise GeminiTemporaryError(
        "Gemini не відповів після трьох спроб."
    )


# =====================================
# СТВОРЕННЯ НОВИН
# =====================================

def create_news_post(item):
    prompt = f"""
Ти професійний український журналіст і редактор
Telegram-каналу про Counter-Strike 2.

Перетвори інформацію з джерела на цікаву новину українською мовою.

Заголовок джерела:
{item["title"]}

Текст джерела:
{item["summary"]}

Правила:
1. Пиши природною українською мовою.
2. Не залишай англійські речення.
3. Назви команд, гравців і карт залишай оригінальними.
4. Не вигадуй фактів, дат, результатів або цитат.
5. Поясни, чому новина цікава гравцям.
6. Не додавай посилань.
7. Обсяг приблизно 80–140 слів.

Поверни тільки готовий допис українською мовою.
"""

    try:
        post = generate_with_gemini(prompt)

        if is_ukrainian_text(post):
            return post

    except (GeminiTemporaryError, GeminiPermanentError) as error:
        logging.warning("Не вдалося створити новину: %s", error)

    return None


# =====================================
# НАВЧАЛЬНІ ПУБЛІКАЦІЇ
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


def create_topic_fallback(topic):
    return f"""
🎯 {topic}

У CS2 важливо не діяти автоматично, а розуміти ситуацію на карті
та враховувати дії суперників і союзників.

📌 На що варто звертати увагу:
1. Заздалегідь продумуй свої дії перед початком раунду.
2. Повідомляй команді важливу інформацію.
3. Не поспішай вступати в невигідні перестрілки.
4. Використовуй спорядження з конкретною метою.
5. Аналізуй власні помилки після завершення раунду.

💡 Регулярна практика та командна взаємодія допомагають
краще розуміти гру й ухвалювати правильні рішення.
"""


def create_interesting_post():
    topic = choose_topic()

    prompt = f"""
Ти досвідчений український тренер з Counter-Strike 2.

Створи корисну публікацію для українського Telegram-каналу.

ГОЛОВНА ТЕМА:
{topic}

Важливо:
- Увесь допис повинен стосуватися саме цієї теми.
- Пиши виключно українською мовою.
- Не використовуй російські речення.
- Не вигадуй ігрових механік.
- Дай 3–5 конкретних практичних порад.
- Поясни, як застосувати їх у справжньому матчі.
- Не додавай посилань.
- Обсяг 100–160 слів.

Поверни тільки готовий допис українською мовою.
"""

    try:
        post = generate_with_gemini(prompt)

        if is_ukrainian_text(post):
            return topic, post

    except (GeminiTemporaryError, GeminiPermanentError) as error:
        logging.warning(
            "Не вдалося створити навчальний матеріал: %s",
            error
        )

    return topic, create_topic_fallback(topic)


# =====================================
# TELEGRAM
# =====================================

def send_telegram(text):
    if not is_ukrainian_text(text):
        raise RuntimeError(
            "Публікацію зупинено: текст не пройшов перевірку української мови."
        )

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

    logging.info("Публікацію успішно надіслано в Telegram.")


# =====================================
# ГОЛОВНА ФУНКЦІЯ
# =====================================

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задано BOT_TOKEN у GitHub Secrets.")

    if not CHAT_ID:
        raise RuntimeError("Не задано CHAT_ID у GitHub Secrets.")

    init_database()

    now = datetime.now(KYIV_TIMEZONE)

    # Публікація лише о 12:00 за київським часом.
    if now.hour != 12:
        logging.info(
            "Зараз %s за Києвом. Час публікації — 12:00.",
            now.strftime("%H:%M")
        )
        return

    # Не дозволяємо публікувати більше одного разу на день.
    if already_posted_today():
        logging.info(
            "Сьогоднішню публікацію вже надіслано."
        )
        return

    logging.info("CS2 NEWS BOT запущено.")

    if not GEMINI_API_KEY:
        logging.warning(
            "Gemini API key відсутній. "
            "Використовуватимуться резервні матеріали."
        )

    items = get_recent_items()

    if items:
        item = items[0]

        logging.info(
            "Знайдено новину: %s",
            item["title"]
        )

        post = create_news_post(item)

        if post:
            send_telegram(post)

            remember_daily_post()
            remember_post(item["url"])

            logging.info("Новину успішно опубліковано.")
            return

        logging.warning(
            "Не вдалося підготувати новину. "
            "Створюємо навчальну публікацію."
        )

    else:
        logging.info(
            "Свіжих новин немає. Створюємо навчальну публікацію."
        )

    topic, post = create_interesting_post()

    send_telegram(post)

    remember_daily_post()
    remember_topic(topic)

    logging.info(
        "Навчальну публікацію успішно опубліковано: %s",
        topic
    )


if __name__ == "__main__":
    main()
