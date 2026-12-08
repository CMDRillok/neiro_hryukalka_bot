"""Общее состояние приложения, разделяемое обработчиками."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import defaultdict
from dataclasses import dataclass, field

from aiogram import Bot

from .config import AppConfig
from .db import Database
from .dedup import DedupCache
from .llm import LLMClient
from .server import LlamaServer


@dataclass
class App:
    config: AppConfig
    bot: Bot
    db: Database
    llm: LLMClient
    server: LlamaServer
    bot_username: str = ""
    started_at: float = field(default_factory=time.time)
    semaphore: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(1))
    chat_locks: dict[int, asyncio.Lock] = field(default_factory=lambda: defaultdict(asyncio.Lock))
    last_reply: dict[int, float] = field(default_factory=dict)
    last_owner_alert: float = 0.0
    dedup: DedupCache = field(default_factory=lambda: DedupCache(0))

    def chat_allowed(self, chat_id: int) -> bool:
        allowed = self.config.bot.allowed_chats
        return not allowed or chat_id in allowed

    @property
    def uptime(self) -> str:
        seconds = int(time.time() - self.started_at)
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours} ч {minutes} мин"
        if minutes:
            return f"{minutes} мин {seconds} с"
        return f"{seconds} с"

    async def notify_owner(self, text: str, *, throttle: float = 0.0) -> None:
        now = time.time()
        if throttle and now - self.last_owner_alert < throttle:
            return
        self.last_owner_alert = now
        with contextlib.suppress(Exception):
            await self.bot.send_message(self.config.owner_id, text)
