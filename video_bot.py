
import os
import re
import html
import time
import sqlite3
import logging
import random
from datetime import datetime, timezone

import requests
import yt_dlp


# =========================
# НАЛАШТУВАННЯ
# =========================

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

DB_PATH = "data/video_posted.sqlite3"

MIN_DURATION = 15
MAX_DURATION = 180

HEADERS = {
    "User-Agent": "CS2EducationalVideoBot/1.0"
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)


# =========================
# НАВЧАЛЬНІ ТЕМИ
# =========================

SEARCH_QUERIES = [
    "CS2 smoke lineup tutorial",
    "CS2 Mirage smokes guide",
    "CS2 Dust2 smoke lineup",
    "CS2 flashbang tutorial",
    "CS2 molotov lineup",
    "CS2 grenade guide",
    "CS2 prefire tutorial",
    "CS2 crosshair placement guide",
    "CS2 recoil control tutorial",
    "CS2 movement tutorial",
    "CS2 positioning tips",
    "CS2 utility guide"
]

TIKTOK_TAGS = [
    "cs2smokes",
    "cs2tutorial",
    "cs2utility",
    "cs2lineups"
]

EDUCATIONAL_WORDS = [
    "smoke", "smokes", "smoking",
    "flash", "flashbang", "flashes",
    "molotov", "molly",
    "grenade", "utility",
    "lineup", "lineups",
    "tutorial", "guide", "how to",
    "tips", "trick", "tricks",
    "prefire", "crosshair",
    "recoil", "spray",
    "position", "positioning",
    "movement", "counter-strafe",
    "nade", "throw"
]

BAD_WORDS = [
    "full match", "full game",
    "live stream", "livestream",
    "watch party", "vod",
    "tournament highlights",
    "best moments of the tournament",
    "full tournament",
    "entire match",
    "pro match",
    "official broadcast",
    "finals full",
    "semi final full"
]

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
# ПЕРЕВІРКА ВІДЕО
# =========================

def clean_url(url):
    if not url:
        return None

    return url.strip().split("?")[0] if "tiktok.com" in url else url.strip()


def is_educational(title, description=""):
    text = (title + " " + description).lower()

    if any(word in text for word in BAD_WORDS):
        return False

    return any(word in text for word in EDUCATIONAL_WORDS)


def valid_duration(duration):
    try:
        duration = float(duration)
    except (TypeError, ValueError):
        return False

    return MIN_DURATION <= duration <= MAX_DURATION


def make_video(source, title, url, duration, description=""):
    if not title or not url:
        return None

    if not url.startswith("http"):
        return None

    if not valid_duration(duration):
        return None

    if not is_educational(title, description):
        return None

    url = clean_url(url)

    if not url or already_posted(url):
        return None

    return {
        "source": source,
        "title": title.strip(),
        "url": url,
        "duration": int(float(duration))
    }


# =========================
# YOUTUBE
# =========================

def search_youtube():
    logging.info("Шукаю короткі навчальні відео на YouTube...")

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
            for query in SEARCH_QUERIES:
                try:
                    info = ydl.extract_info(
                        f"ytsearch10:{query}",
                        download=False
                    )

                    for item in (info or {}).get("entries", []):
                        if not item:
                            continue

                        video_id = item.get("id")
                        url = item.get("webpage_url")

                        if not url and video_id:
                            url = (
                                "https://www.youtube.com/watch?v="
                                + video_id
                            )

                        video = make_video(
                            "YouTube",
                            item.get("title", ""),
                            url,
                            item.get("duration"),
                            item.get("description", "")
                        )

                        if video:
                            results.append(video)

                except Exception as error:
                    logging.warning(
                        "Помилка пошуку YouTube: %s",
                        error
                    )

    except Exception as error:
        logging.error("YouTube недоступний: %s", error)

    logging.info("YouTube: придатних відео %s", len(results))

    return results


# =========================
# TIKTOK
# =========================

def search_tiktok():
    logging.info("Шукаю навчальні відео в TikTok...")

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
            for tag in TIKTOK_TAGS:
                try:
                    page = f"https://www.tiktok.com/tag/{tag}"

                    info = ydl.extract_info(
                        page,
                        download=False
                    )

                    for item in (info or {}).get("entries", []):
                        if not item:
                            continue

                        url = (
                            item.get("webpage_url")
                            or item.get("url")
                        )

                        if not url or not url.startswith("http"):
                            continue

                        video = make_video(
                            "TikTok",
                            item.get("title", ""),
                            url,
                            item.get("duration"),
                            item.get("description", "")
                        )

                        if video:
                            results.append(video)

                except Exception as error:
                    logging.warning(
                        "TikTok #%s недоступний: %s",
                        tag,
                        error
                    )

    except Exception as error:
        logging.error("Помилка TikTok: %s", error)

    logging.info("TikTok: придатних відео %s", len(results))

    return results


# =========================
# REDDIT
# =========================

def search_reddit():
    logging.info("Шукаю навчальні кліпи на Reddit...")

    results = []

    queries = [
        "CS2 smoke lineup",
        "CS2 flashbang",
        "CS2 molotov lineup",
        "CS2 tutorial",
        "CS2 utility"
    ]

    for query in queries:
        try:
            response = requests.get(
                "https://www.reddit.com/search.json",
                params={
                    "q": query,
                    "sort": "new",
                    "t": "month",
                    "limit": 25,
                    "type": "link"
                },
                headers=HEADERS,
                timeout=20
            )

            response.raise_for_status()

            posts = (
                response.json()
                .get("data", {})
                .get("children", [])
            )

            for post in posts:
                data = post.get("data", {})

                title = data.get("title", "")
                permalink = data.get("permalink", "")

                if not permalink:
                    continue

                media = data.get("media") or {}
                reddit_video = media.get("reddit_video") or {}

                duration = reddit_video.get("duration")

                if not duration:
                    duration = (
                        data.get("secure_media", {})
                        .get("reddit_video", {})
                        .get("duration")
                    )

                url = "https://www.reddit.com" + permalink

                video = make_video(
                    "Reddit",
                    title,
                    url,
                    duration,
                    data.get("selftext", "")
                )

                if video:
                    results.append(video)

        except Exception as error:
            logging.warning(
                "Помилка Reddit: %s",
                error
            )

        time.sleep(1)

    logging.info("Reddit: придатних відео %s", len(results))

    return results


# =========================
# УКРАЇНСЬКИЙ ОПИС
# =========================

def generate_caption(video):
    fallback = (
        "🎯 Корисний короткий момент для твоєї гри в CS2!\n\n"
        "Переглянь прийом і спробуй використати його "
        "у наступному матчі."
    )

    if not GEMINI_API_KEY:
        return fallback

    prompt = f"""
Створи короткий допис українською мовою для Telegram-каналу
про навчальне відео з Counter-Strike 2.

Назва відео: {video['title']}
Джерело: {video['source']}
Тривалість: {video['duration']} секунд.

Правила:
1. Заголовок має точно відповідати темі відео.
2. Напиши 2-3 короткі речення.
3. Поясни, чому цей прийом корисний гравцю.
4. Не вигадуй зміст відео, якого немає в назві.
5. Не вигадуй позиції, координати, результати чи імена.
6. Пиши грамотною природною українською.
7. Додай 1-2 доречні емодзі.
8. Не додавай посилання.
9. Не пиши англійськими реченнями.

Поверни тільки готовий допис.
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

        if (
            len(text) >= 30
            and re.search(r"[А-Яа-яІіЇїЄєҐґ]", text)
        ):
            return text

    except Exception as error:
        logging.warning("Gemini недоступний: %s", error)

    return fallback


# =========================
# ВИБІР ВІДЕО
# =========================

def choose_video(videos):
    unique = {}

    for video in videos:
        if not already_posted(video["url"]):
            unique[video["url"]] = video

    candidates = list(unique.values())

    if not candidates:
        return None

    # Надаємо перевагу навчальним відео,
    # які мають конкретну тему в назві.
    random.shuffle(candidates)

    candidates.sort(
        key=lambda item: (
            "tutorial" in item["title"].lower()
            or "lineup" in item["title"].lower()
            or "guide" in item["title"].lower()
        ),
        reverse=True
    )

    return candidates[0]


# =========================
# TELEGRAM
# =========================

def send_telegram(video, caption):
    if not BOT_TOKEN or not CHAT_ID:
        logging.error("Не задано BOT_TOKEN або CHAT_ID.")
        return False

    text = (
        "🎓 <b>CS2: НАВЧАЛЬНЕ ВІДЕО</b>\n\n"
        f"{html.escape(caption)}\n\n"
        f"⏱ Тривалість: {video['duration']} сек.\n"
        f"▶️ <a href=\"{html.escape(video['url'], quote=True)}\">"
        "Дивитися відео</a>\n\n"
        f"<i>Джерело: {html.escape(video['source'])}</i>"
    )

    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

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
            logging.error("Telegram помилка: %s", result)
            return False

        logging.info("Навчальне відео опубліковано.")
        return True

    except Exception as error:
        logging.error("Помилка публікації: %s", error)
        return False


# =========================
# ГОЛОВНА ФУНКЦІЯ
# =========================

def main():
    logging.info("Запуск CS2 Educational Video Bot.")

    init_db()

    videos = []

    videos.extend(search_youtube())
    videos.extend(search_tiktok())
    videos.extend(search_reddit())

    logging.info(
        "Усього знайдено придатних відео: %s",
        len(videos)
    )

    video = choose_video(videos)

    if not video:
        logging.warning(
            "Не знайдено короткого навчального відео. "
            "Сьогодні публікації не буде."
        )
        return

    logging.info(
        "Обрано: %s | %s | %s секунд",
        video["source"],
        video["title"],
        video["duration"]
    )

    caption = generate_caption(video)

    if send_telegram(video, caption):
        remember_video(video["url"], video["source"])


if __name__ == "__main__":
    main()
