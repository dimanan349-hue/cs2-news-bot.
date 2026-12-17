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
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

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
                headers={"User-Agent": "CS2NewsBot/1.0 (RSS reader)"},
                timeout=25,
            )
            response.raise_for_status()
            feed = feedparser.parse(response.content)

            for entry in feed.entries:
                link = (entry.get("link") or "").strip()
                title = clean_text(entry.get("title"))
                summary = clean_text(entry.get("summary") or entry.get("description"))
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
                    "source": feed.feed.get("title", feed_url),
                })
        except Exception as exc:
            print(f"Не вдалося прочитати RSS {feed_url}: {exc}")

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
        row = conn.execute("SELECT 1 FROM posted WHERE url = ?", (url,)).fetchone()
        return row is not None


def remember_post(url):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO posted(url, posted_at) VALUES (?, ?)",
            (url, datetime.now(timezone.utc).isoformat()),
        )


def write_with_ai(item):
    prompt = f"""
Ти — редактор українського Telegram-каналу про Counter-Strike 2.
Перепиши новину для українських гравців природною, живою українською мовою.

Правила:
- Пиши лише на основі наданих назви та опису. Не вигадуй факти, результати,
  дати, цитати, суми чи подробиці, яких немає у вхідних даних.
- Якщо опису мало, зроби короткий допис на основі заголовка без домислів.
- 2–4 короткі речення, приблизно 40–75 слів.
- Додай доречні емодзі, але не більше 3.
- Не додавай фальшивих закликів, хештегів або вигаданих джерел.
- Не перекладай імена команд та гравців довільно.
- Поверни тільки готовий текст допису, без лапок і пояснень.

Джерело: {item['source']}
Заголовок: {item['title']}
Опис: {item['summary'] or 'Опис відсутній'}
"""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    response = requests.post(
        url,
        headers={"x-goog-api-key": GEMINI_API_KEY},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.45, "maxOutputTokens": 260},
        },
        timeout=45,
    )
    response.raise_for_status()
    data = response.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    if not text:
        raise RuntimeError("Gemini повернув порожній текст.")
    return text


def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message[:4000],
            "disable_web_page_preview": False,
        },
        timeout=25,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API: {result}")
    return result


def main():
    init_db()
    items = get_recent_items()
    if not items:
        print("Нових матеріалів у RSS не знайдено.")
        return

    item = next((entry for entry in items if not was_posted(entry["link"])), None)
    if item is None:
        print("Усі знайдені матеріали вже публікувалися.")
        return

    ai_text = write_with_ai(item)
    message = (
        "📰 CS2 NEWS\n\n"
        f"{ai_text}\n\n"
        f"🔗 Джерело: {item['link']}"
    )
    send_telegram(message)
    remember_post(item["link"])
    print(f"Опубліковано: {item['title']}")


if __name__ == "__main__":
    main()
