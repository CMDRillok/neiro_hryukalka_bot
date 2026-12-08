"""SQLite: настройки (промпт) и история сообщений чатов."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from .prompts import DEFAULT_PROMPT

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL,
    message_id INTEGER,
    role       TEXT NOT NULL,
    author     TEXT NOT NULL DEFAULT '',
    text       TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
"""


@dataclass(frozen=True, slots=True)
class HistoryMessage:
    role: str
    author: str
    text: str


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(_SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("База данных не подключена")
        return self._db

    async def get_setting(self, key: str) -> str | None:
        async with self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)) as cursor:
            row = await cursor.fetchone()
        return str(row["value"]) if row else None

    async def set_setting(self, key: str, value: str) -> None:
        await self.db.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self.db.commit()

    async def get_prompt(self) -> str:
        return await self.get_setting("system_prompt") or DEFAULT_PROMPT

    async def set_prompt(self, text: str) -> None:
        await self.set_setting("system_prompt", text.strip())

    async def reset_prompt(self) -> None:
        await self.db.execute("DELETE FROM settings WHERE key = 'system_prompt'")
        await self.db.commit()

    async def add_message(
        self,
        chat_id: int,
        message_id: int | None,
        role: str,
        author: str,
        text: str,
    ) -> None:
        await self.db.execute(
            "INSERT INTO messages(chat_id, message_id, role, author, text, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (chat_id, message_id, role, author[:128], text, time.time()),
        )
        await self.db.commit()

    async def history(self, chat_id: int, limit: int) -> list[HistoryMessage]:
        if limit <= 0:
            return []
        async with self.db.execute(
            "SELECT role, author, text FROM messages "
            "WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, limit),
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            HistoryMessage(role=str(row["role"]), author=str(row["author"]), text=str(row["text"]))
            for row in reversed(rows)
        ]

    async def count_messages(self) -> int:
        async with self.db.execute("SELECT COUNT(*) AS n FROM messages") as cursor:
            row = await cursor.fetchone()
        return int(row["n"]) if row else 0

    async def trim(self, chat_id: int, keep: int = 200) -> None:
        """Оставляет в чате только последние keep сообщений."""
        await self.db.execute(
            "DELETE FROM messages WHERE chat_id = ? AND id NOT IN ("
            "  SELECT id FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?"
            ")",
            (chat_id, chat_id, keep),
        )
        await self.db.commit()
