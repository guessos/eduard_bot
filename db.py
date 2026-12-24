"""SQLite-хранилище. Telegram не отдаёт ботам историю чата, поэтому бот
сам сохраняет всё, что видит.

* users     — участники (для похвалы, дуэлей и прожарки);
* messages  — тексты (подписи для демотиваторов, цели для прожарки);
* photos    — file_id картинок для демотиваторов;
* dialogue  — история разговора для контекста нейросети;
* kv        — служебные значения: счётчики, id основной беседы и т.п.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import aiosqlite

import config

DB_PATH = config.DB_PATH


def _utc_now() -> str:
    return datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="seconds")


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id   INTEGER NOT NULL,
                chat_id   INTEGER NOT NULL,
                username  TEXT,
                full_name TEXT,
                seen_at   TEXT NOT NULL,
                PRIMARY KEY (user_id, chat_id)
            );
            CREATE TABLE IF NOT EXISTS messages (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id    INTEGER NOT NULL,
                message_id INTEGER,
                user_id    INTEGER,
                author     TEXT,
                text       TEXT NOT NULL,
                added_at   TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS photos (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id  INTEGER NOT NULL,
                file_id  TEXT NOT NULL,
                user_id  INTEGER,
                added_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS dialogue (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id  INTEGER NOT NULL,
                role     TEXT NOT NULL,
                author   TEXT,
                text     TEXT NOT NULL,
                added_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS kv (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_msg_chat ON messages(chat_id, id);
            CREATE INDEX IF NOT EXISTS idx_photo_chat ON photos(chat_id);
            CREATE INDEX IF NOT EXISTS idx_dialogue_chat ON dialogue(chat_id, id);
            """
        )
        await conn.commit()


# --- kv -----------------------------------------------------------------------


async def kv_get(key: str, default: str | None = None) -> str | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute("SELECT value FROM kv WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
    return row[0] if row else default


async def kv_set(key: str, value: str) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO kv(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await conn.commit()


async def incr_counter(key: str) -> int:
    """Увеличивает счётчик на 1 и возвращает новое значение."""
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO kv(key, value) VALUES (?, '1') "
            "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT)",
            (key,),
        )
        async with conn.execute("SELECT value FROM kv WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        await conn.commit()
    return int(row[0])


# --- Участники ------------------------------------------------------------------


async def upsert_user(chat_id: int, user_id: int, username: str | None, full_name: str | None) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            """INSERT INTO users (user_id, chat_id, username, full_name, seen_at) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(user_id, chat_id) DO UPDATE SET
                 username = excluded.username, full_name = excluded.full_name, seen_at = excluded.seen_at""",
            (user_id, chat_id, username, full_name, _utc_now()),
        )
        await conn.commit()


async def get_random_user(chat_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT user_id, username, full_name FROM users WHERE chat_id = ? ORDER BY RANDOM() LIMIT 1", (chat_id,)
        ) as cur:
            row = await cur.fetchone()
    return {"user_id": row[0], "username": row[1], "full_name": row[2]} if row else None


async def get_user_by_username(chat_id: int, username: str) -> tuple[int | None, str | None]:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT user_id, full_name FROM users WHERE chat_id = ? AND LOWER(username) = LOWER(?) LIMIT 1",
            (chat_id, username.lstrip("@")),
        ) as cur:
            row = await cur.fetchone()
    return (row[0], row[1]) if row else (None, None)


# --- Сообщения и фото -------------------------------------------------------------


async def save_message(
    chat_id: int, text: str, author: str | None, user_id: int | None, message_id: int | None = None
) -> None:
    if len(text.strip()) < 3:
        return
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO messages (chat_id, message_id, user_id, author, text, added_at) VALUES (?, ?, ?, ?, ?, ?)",
            (chat_id, message_id, user_id, author, text.strip()[:400], _utc_now()),
        )
        await conn.commit()


async def get_recent_message_for_roast(chat_id: int, minutes: int, exclude_user_id: int | None) -> dict | None:
    """Случайное недавнее сообщение человека — на него бот ответит прожаркой."""
    cutoff = (datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT message_id, user_id, author, text FROM messages "
            "WHERE chat_id = ? AND added_at >= ? AND message_id IS NOT NULL AND user_id IS NOT NULL "
            "AND user_id IS NOT ? ORDER BY RANDOM() LIMIT 1",
            (chat_id, cutoff, exclude_user_id),
        ) as cur:
            row = await cur.fetchone()
    return {"message_id": row[0], "user_id": row[1], "author": row[2], "text": row[3]} if row else None


async def get_random_messages(chat_id: int, count: int = 2) -> list[str]:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT text FROM messages WHERE chat_id = ? ORDER BY RANDOM() LIMIT ?", (chat_id, count)
        ) as cur:
            rows = await cur.fetchall()
    return [r[0] for r in rows]


async def get_random_message_by_user(chat_id: int, user_id: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT text FROM messages WHERE chat_id = ? AND user_id = ? ORDER BY RANDOM() LIMIT 1", (chat_id, user_id)
        ) as cur:
            row = await cur.fetchone()
    return row[0] if row else None


async def get_user_messages(chat_id: int, user_id: int, limit: int = 5) -> list[str]:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT text FROM messages WHERE chat_id = ? AND user_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, user_id, limit),
        ) as cur:
            rows = await cur.fetchall()
    return [r[0] for r in rows]


async def save_photo(chat_id: int, file_id: str, user_id: int | None) -> None:
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO photos (chat_id, file_id, user_id, added_at) VALUES (?, ?, ?, ?)",
            (chat_id, file_id, user_id, _utc_now()),
        )
        await conn.commit()


async def get_random_photo(chat_id: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT file_id FROM photos WHERE chat_id = ? ORDER BY RANDOM() LIMIT 1", (chat_id,)
        ) as cur:
            row = await cur.fetchone()
    return row[0] if row else None


async def get_random_photo_by_user(chat_id: int, user_id: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT file_id FROM photos WHERE chat_id = ? AND user_id = ? ORDER BY RANDOM() LIMIT 1",
            (chat_id, user_id),
        ) as cur:
            row = await cur.fetchone()
    return row[0] if row else None


async def count_records(chat_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute("SELECT COUNT(*) FROM messages WHERE chat_id = ?", (chat_id,)) as cur:
            msgs = (await cur.fetchone())[0]
        async with conn.execute("SELECT COUNT(*) FROM photos WHERE chat_id = ?", (chat_id,)) as cur:
            photos = (await cur.fetchone())[0]
    return {"messages": msgs, "photos": photos}


# --- Диалог ---------------------------------------------------------------------


async def save_turn(chat_id: int, role: str, text: str, author: str | None = None) -> None:
    if not text.strip():
        return
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO dialogue (chat_id, role, author, text, added_at) VALUES (?, ?, ?, ?, ?)",
            (chat_id, role, (author or "")[:64], text.strip()[:700], _utc_now()),
        )
        # Держим не больше 5000 реплик на чат.
        await conn.execute(
            "DELETE FROM dialogue WHERE chat_id = ? AND id <= "
            "(SELECT id FROM dialogue WHERE chat_id = ? ORDER BY id DESC LIMIT 1 OFFSET 5000)",
            (chat_id, chat_id),
        )
        await conn.commit()


async def get_history(chat_id: int, limit: int) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as conn:
        async with conn.execute(
            "SELECT role, author, text FROM dialogue WHERE chat_id = ? ORDER BY id DESC LIMIT ?", (chat_id, limit)
        ) as cur:
            rows = await cur.fetchall()
    return [{"role": r, "author": a, "text": t} for r, a, t in reversed(rows)]
