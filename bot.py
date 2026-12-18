
import os
import re
import time
import html
import sqlite3
import logging
import random
import calendar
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

# Публікуємо тільки новини не старші трьох днів.
DAYS_BACK = 3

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
# ПЕРЕВІРКА УКРАЇНСЬКОЇ МОВИ
# =====================================

def is_ukrainian_text(text):
    """
    Перевіряє, чи текст справді написаний кирилицею,
    а не складається переважно з англійських речень.
    """

    letters = re.findall(r"[A-Za-zА-Яа-яІіЇїЄєҐґ]", text)

    if len(letters) < 60:
        return False

    cyrillic = re.findall(r"[А-Яа-яІіЇїЄєҐґ]", text)

    if len(cyrillic) < 60:
        return False

    ratio = len(cyrillic) / len(letters)

    return ratio >= 0.35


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
                        calendar.timegm(entry.published_parsed),
                        tz=timezone.utc
                    )

                elif entry.get("updated_parsed"):
                    published = datetime.fromtimestamp(
                        calendar.timegm(entry.updated_parsed),
                        tz=timezone.utc
                    )

                # Якщо дата відома і новина застаріла — пропускаємо.
                if published and published < cutoff:
                    continue

                summary = clean_text(summary)

                items.append({
                    "title": title,
                    "summary": summary[:3500],
                    "url": url,
                    "published": published
                })

        except Exception as error:
            logging.warning("Помилка RSS: %s", error)

    # Найсвіжіші новини — першими.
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
                logging.warning(
                    "Gemini HTTP %s: %s",
                    response.status_code,
                    response.text[:500]
                )

                raise GeminiTemporaryError(
                    f"Тимчасова помилка Gemini HTTP {response.status_code}"
                )

            if response.status_code >= 400:
                logging.error(
                    "Gemini HTTP %s: %s",
                    response.status_code,
                    response.text[:1000]
                )

                raise GeminiPermanentError(
                    f"Помилка Gemini HTTP {response.status_code}"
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

            logging.info("Gemini успішно створив текст.")

            return result

        except GeminiPermanentError:
            raise

        except GeminiTemporaryError as error:
            logging.warning("%s", error)

        except requests.exceptions.Timeout:
            logging.warning(
                "Час очікування Gemini вичерпано. Спроба %s/3.",
                attempt + 1
            )

        except requests.exceptions.RequestException as error:
            logging.warning(
                "Помилка з'єднання з Gemini: %s",
                error
            )

        except (ValueError, KeyError) as error:
            logging.warning(
                "Помилка обробки відповіді Gemini: %s",
                error
            )

        if attempt < 2:
            pause = 10 * (attempt + 1)

            logging.info(
                "Повторна спроба через %s секунд.",
                pause
            )

            time.sleep(pause)

    raise GeminiTemporaryError(
        "Gemini не відповів після трьох спроб."
    )


# =====================================
# СТВОРЕННЯ УКРАЇНСЬКОЇ НОВИНИ
# =====================================

def create_news_post(item):
    prompt = f"""
Ти професійний український журналіст і редактор
великого Telegram-каналу про Counter-Strike 2.

ТВОЄ ЗАВДАННЯ:
Перетвори інформацію з англомовного джерела
на повноцінну, цікаву та грамотну НОВИНУ УКРАЇНСЬКОЮ МОВОЮ.

ВАЖЛИВО:
Джерело написане англійською, але готова публікація
повинна бути українською мовою.

Заголовок джерела:
{item["title"]}

Текст джерела:
{item["summary"]}

ПРАВИЛА:
1. Пиши виключно українською мовою.
2. Не залишай англійські речення з оригіналу.
3. Не роби дослівний машинний переклад.
4. Переказуй новину природно, як український журналіст.
5. Назви команд, гравців, турнірів та карт залишай оригінальними:
   NAVI, FURIA, Vitality, Mirage, Dust2 тощо.
6. Не перекладай імена та назви команд.
7. Не вигадуй фактів, дат, результатів, рахунків або цитат.
8. Якщо інформації мало, чесно напиши тільки те, що відомо.
9. Поясни, чому новина цікава українським гравцям.
10. Не додавай посилань на джерела.

СТИЛЬ:
Живий, грамотний, сучасний український.
Без канцеляризмів і дивних машинних фраз.
Не використовуй російську мову.
Не пиши англійські абзаци.

ФОРМАТ:

🔥 Цікавий український заголовок

2–4 короткі абзаци з головною інформацією.

📌 Чому це важливо?
Коротке пояснення, якщо воно доречне.

Використовуй 2–5 доречних емодзі.
Обсяг приблизно 80–140 слів.

Поверни тільки готову українськомовну публікацію.
"""

    # Якщо Gemini повернув англійську, просимо виправити.
    for language_attempt in range(2):
        try:
            post = generate_with_gemini(prompt)

            if is_ukrainian_text(post):
                return post

            logging.warning(
                "Gemini повернув текст не українською мовою. "
                "Спроба виправити мову."
            )

            prompt = f"""
Попередній результат був написаний не українською мовою.

Перепиши його ПОВНІСТЮ українською мовою.
Не залишай англійських речень.
Назви команд, гравців і карт можеш залишити оригінальними.

Інформація для новини:
Заголовок: {item["title"]}
Джерело: {item["summary"]}

Створи природну українську Telegram-новину.
Не вигадуй фактів.
Обсяг 80–140 слів.
Поверни тільки готовий допис українською мовою.
"""

        except (GeminiTemporaryError, GeminiPermanentError) as error:
            logging.warning(
                "Не вдалося створити новину через Gemini: %s",
                error
            )
            return None

    logging.warning(
        "Новину пропущено: не вдалося отримати український текст."
    )

    return None


# =====================================
# НАВЧАЛЬНІ МАТЕРІАЛИ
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
    return (
        f"🎯 {topic}\n\n"
        "Щоб покращити свою гру, не намагайся змінити "
        "все одразу. Зосередься на одній навичці та "
        "поступово відпрацьовуй її під час матчів.\n\n"
        "📌 Як тренуватися:\n"
        "1. Перед грою визнач, що саме хочеш покращити.\n"
        "2. Під час матчу звертай увагу на цю навичку.\n"
        "3. Після гри згадай одну вдалу ситуацію та одну помилку.\n"
        "4. Наступного разу спробуй виправити саме цю помилку.\n\n"
        "💡 Не оцінюй прогрес лише за перемогами. "
        "Аналіз власних рішень допомагає краще розуміти гру.\n\n"
        "🔥 Регулярна практика складається з маленьких кроків!"
    )


def create_interesting_post():
    topic = choose_topic()

    prompt = f"""
Ти досвідчений український тренер з Counter-Strike 2.

Створи цікаву та корисну публікацію для українського Telegram-каналу.

ТЕМА:
{topic}

ОБОВ'ЯЗКОВО:
- Пиши виключно українською мовою.
- Не використовуй англійські речення.
- Не використовуй російську мову.
- Не вигадуй ігрових механік, команд або налаштувань.
- Дай 3–5 практичних порад.
- Поясни, як застосувати їх у справжньому матчі.
- Не повторюй одну думку кілька разів.
- Не додавай посилань.
- Не обіцяй гарантованого підвищення рейтингу.

ФОРМАТ:

🎯 Зрозумілий заголовок

Короткий вступ.

📌 Що варто робити?
Кілька конкретних порад.

💡 Корисна порада:
Практичне пояснення.

🔥 Коротке завершення.

Використовуй 3–6 доречних емодзі.
Обсяг 100–160 слів.

Поверни тільки готовий допис українською мовою.
"""

    try:
        post = generate_with_gemini(prompt)

        if is_ukrainian_text(post):
            return topic, post

        logging.warning(
            "Навчальний матеріал від Gemini не українською. "
            "Використовуємо український резервний текст."
        )

    except (GeminiTemporaryError, GeminiPermanentError) as error:
        logging.warning(
            "Gemini недоступний для навчального матеріалу: %s",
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

    logging.info("Українську публікацію успішно надіслано в Telegram.")


# =====================================
# ГОЛОВНА ФУНКЦІЯ
# =====================================

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задано BOT_TOKEN.")

    if not CHAT_ID:
        raise RuntimeError("Не задано CHAT_ID.")

    init_database()

    if not GEMINI_API_KEY:
        logging.warning(
            "GEMINI_API_KEY відсутній. "
            "Бот використовуватиме резервні українські матеріали."
        )

    logging.info("CS2 NEWS BOT запущено.")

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

    remember_topic(topic)

    logging.info(
        "Український матеріал опубліковано: %s",
        topic
    )


if __name__ == "__main__":
    main()
