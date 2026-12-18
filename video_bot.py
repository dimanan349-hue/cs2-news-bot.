
import os
import re
import time
import html
import sqlite3
import logging
import random
from datetime import datetime, timezone

import requests
import feedparser
import yt_dlp


# =========================
# НАЛАШТУВАННЯ
# =========================

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

DB_PATH = "data/video_posted.sqlite3"

MAX_VIDEO_AGE_DAYS = 7
MAX_CANDIDATES_PER_SOURCE = 10

HEADERS = {
    "User-Agent": "CS2VideoBot/1.0"
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)


# =========================
# БАЗА ДАНИХ
# =========================

def init_db():
    os.makedirs("data", exist_ok=True)

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posted_videos (
                url TEXT PRIMARY KEY,
                source TEXT,
                posted_at TEXT
            )
        """)


def already_posted(url):
    with sqlite3.connect(DB_PATH) as conn:
        result = conn.execute(
            "SELECT 1 FROM posted_videos WHERE url = ?",
            (url,)
        ).fetchone()

    return result is not None


def remember_video(url, source):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO posted_videos
            (url, source, posted_at)
            VALUES (?, ?, ?)
            """,
            (
                url,
                source,
                datetime.now(timezone.utc).isoformat()
            )
        )


# =========================
# ДОПОМОГА ДЛЯ ПОШУКУ
# =========================

def clean_url(url):
    if not url:
        return None

    url = url.strip()

    if "youtube.com/shorts/" in url:
        return url.split("?")[0]

    if "youtu.be/" in url:
        return url.split("?")[0]

    if "youtube.com/watch" in url:
        return url.split("&")[0]

    if "tiktok.com/" in url:
        return url.split("?")[0]

    if "reddit.com/" in url:
        return url.split("?")[0]

    return url


def is_cs2_related(title, description=""):
    text = (title + " " + description).lower()

    keywords = [
        "cs2",
        "cs:go",
        "counter-strike",
        "counter strike",
        "counterstrike",
        "mirage",
        "dust2",
        "inferno",
        "ancient",
        "anubis",
        "nuke",
        "overpass",
        "vertigo",
        "csgo"
    ]

    return any(word in text for word in keywords)


# =========================
# YOUTUBE
# =========================

def search_youtube():
    logging.info("Шукаю відео на YouTube...")

    queries = [
        "CS2 highlights",
        "CS2 best moments",
        "Counter Strike 2 funny moments",
        "CS2 pro plays"
    ]

    results = []

    options = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            for query in queries:
                try:
                    info = ydl.extract_info(
                        f"ytsearch{MAX_CANDIDATES_PER_SOURCE}:{query}",
                        download=False
                    )

                    for item in (info or {}).get("entries", []):
                        if not item:
                            continue

                        title = item.get("title", "")
                        url = item.get("url") or item.get("webpage_url")

                        if not url:
                            continue

                        if not url.startswith("http"):
                            video_id = item.get("id")
                            if video_id:
                                url = f"https://www.youtube.com/watch?v={video_id}"

                        url = clean_url(url)

                        if not url or not is_cs2_related(title):
                            continue

                        results.append({
                            "source": "YouTube",
                            "title": title,
                            "url": url
                        })

                except Exception as error:
                    logging.warning(
                        "Помилка пошуку YouTube: %s",
                        error
                    )

    except Exception as error:
        logging.error("YouTube недоступний: %s", error)

    return results


# =========================
# TIKTOK
# =========================

def search_tiktok():
    logging.info("Шукаю відео в TikTok...")

    results = []

    hashtag_pages = [
        "https://www.tiktok.com/tag/cs2",
        "https://www.tiktok.com/tag/counterstrike2"
    ]

    options = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            for page in hashtag_pages:
                try:
                    info = ydl.extract_info(
                        page,
                        download=False
                    )

                    entries = (info or {}).get("entries", [])

                    for item in entries or []:
                        if not item:
                            continue

                        title = item.get("title", "")
                        url = item.get("url") or item.get("webpage_url")

                        if not url:
                            continue

                        if not url.startswith("http"):
                            continue

                        url = clean_url(url)

                        if not url or "tiktok.com/" not in url:
                            continue

                        results.append({
                            "source": "TikTok",
                            "title": title or "Відео про CS2",
                            "url": url
                        })

                except Exception as error:
                    logging.warning(
                        "TikTok-сторінка недоступна: %s",
                        error
                    )

    except Exception as error:
        logging.error("Помилка TikTok: %s", error)

    return results


# =========================
# REDDIT
# =========================

def search_reddit():
    logging.info("Шукаю відео на Reddit...")

    queries = [
        "CS2",
        "CounterStrike",
        "CS2 highlights"
    ]

    results = []

    for query in queries:
        try:
            url = (
                "https://www.reddit.com/search.rss"
                f"?q={requests.utils.quote(query)}"
                "&sort=new&t=week"
            )

            response = requests.get(
                url,
                headers=HEADERS,
                timeout=20
            )
            response.raise_for_status()

            feed = feedparser.parse(response.content)

            for entry in feed.entries[:MAX_CANDIDATES_PER_SOURCE]:
                title = entry.get("title", "")
                link = entry.get("link", "")

                if not link or not is_cs2_related(title):
                    continue

                link = clean_url(link)

                if not link:
                    continue

                results.append({
                    "source": "Reddit",
                    "title": title,
                    "url": link
                })

        except Exception as error:
            logging.warning(
                "Помилка пошуку Reddit: %s",
                error
            )

    return results


# =========================
# УКРАЇНСЬКИЙ ОПИС
# =========================

def generate_caption(video):
    source = video["source"]
    title = video["title"]

    if not GEMINI_API_KEY:
        return (
            "🎬 Цікаве відео про Counter-Strike 2!\n\n"
            "Переглядай і ділися враженнями в коментарях."
        )

    prompt = f"""
Напиши короткий допис українською мовою для Telegram-каналу
про Counter-Strike 2.

Джерело: {source}
Назва відео: {title}

Вимоги:
- 2-3 короткі речення.
- Природна, грамотна українська.
- Доречні емодзі.
- Не вигадуй, що саме відбувається у відео.
- Не вигадуй результати матчів, імена гравців або факти.
- Не пиши англійськими реченнями.
- Не додавай посилання.
- Зацікав читача переглянути відео.

Поверни тільки готовий текст допису.
"""

    api_url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent"
    )

    try:
        response = requests.post(
            api_url,
            params={"key": GEMINI_API_KEY},
            json={
                "contents": [{
                    "parts": [{"text": prompt}]
                }]
            },
            timeout=30
        )

        response.raise_for_status()
        data = response.json()

        text = (
            data["candidates"][0]["content"]["parts"][0]["text"]
            .strip()
        )

        if len(text) >= 30 and re.search(r"[А-Яа-яІіЇїЄєҐґ]", text):
            return text

    except Exception as error:
        logging.warning("Gemini не створив опис: %s", error)

    return (
        "🎬 Цікаве відео про Counter-Strike 2!\n\n"
        "Переглядай та ділися враженнями в коментарях."
    )


# =========================
# ВИБІР ВІДЕО
# =========================

def choose_video(videos):
    unique = {}
    for video in videos:
        url = clean_url(video.get("url"))

        if not url or already_posted(url):
            continue

        video["url"] = url
        unique[url] = video

    candidates = list(unique.values())

    if not candidates:
        return None

    random.shuffle(candidates)

    return candidates[0]


# =========================
# TELEGRAM
# =========================

def send_telegram(video, caption):
    if not BOT_TOKEN or not CHAT_ID:
        logging.error("Не задано BOT_TOKEN або CHAT_ID.")
        return False

    text = (
        "🔥 <b>CS2 VIDEO OF THE DAY</b>\n\n"
        f"{html.escape(caption)}\n\n"
        f"▶️ <a href=\"{html.escape(video['url'], quote=True)}\">"
        "Дивитися відео</a>\n\n"
        f"<i>Джерело: {html.escape(video['source'])}</i>"
    )

    api_url = (
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    )

    try:
        response = requests.post(
            api_url,
            json={
                "chat_id": CHAT_ID,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": False
            },
            timeout=30
        )

        response.raise_for_status()

        result = response.json()

        if not result.get("ok"):
            logging.error("Telegram повернув помилку: %s", result)
            return False

        logging.info("Відеопублікацію надіслано.")
        return True

    except Exception as error:
        logging.error("Не вдалося надіслати допис: %s", error)
        return False


# =========================
# ГОЛОВНА ФУНКЦІЯ
# =========================

def main():
    logging.info("Запуск CS2 Video Bot.")

    init_db()

    videos = []

    videos.extend(search_youtube())
    videos.extend(search_tiktok())
    videos.extend(search_reddit())

    logging.info("Знайдено матеріалів: %s", len(videos))

    video = choose_video(videos)

    if not video:
        logging.warning(
            "Немає нового придатного відео. Сьогодні нічого не публікую."
        )
        return

    logging.info(
        "Обрано відео з %s: %s",
        video["source"],
        video["title"]
    )

    caption = generate_caption(video)

    if send_telegram(video, caption):
        remember_video(video["url"], video["source"])
    else:
        logging.error(
            "Публікація не вдалася. Відео не позначено як опубліковане."
        )


if __name__ == "__main__":
    main()
