"""Защита от повторной обработки апдейтов и одинаковых сообщений."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable


def normalize_text(text: str) -> str:
    """Приводит текст к виду, удобному для сравнения повторов."""
    return " ".join(text.casefold().split())


class DedupCache:
    """Хранит недавние message_id и тексты в памяти процесса.

    Telegram иногда повторно доставляет апдейт, а пользователи любят отправлять
    одно и то же сообщение несколько раз. Окно задаётся в секундах; 0 отключает
    защиту.
    """

    def __init__(self, window: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.window = max(0.0, window)
        self._clock = clock
        self._messages: dict[tuple[int, int], float] = {}
        self._contents: dict[tuple[int, int, str], float] = {}

    @property
    def enabled(self) -> bool:
        return self.window > 0

    def seen_message(self, chat_id: int, message_id: int) -> bool:
        """True, если этот message_id уже обрабатывался в пределах окна."""
        if not self.enabled:
            return False
        now = self._clock()
        self._prune(now)
        key = (chat_id, message_id)
        previous = self._messages.get(key)
        if previous is not None and now - previous < self.window:
            return True
        self._messages[key] = now
        return False

    def seen_content(self, chat_id: int, author_id: int, text: str) -> bool:
        """True, если тот же автор уже присылал этот текст в пределах окна."""
        if not self.enabled:
            return False
        normalized = normalize_text(text)
        if not normalized:
            return False
        digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()
        now = self._clock()
        self._prune(now)
        key = (chat_id, author_id, digest)
        previous = self._contents.get(key)
        if previous is not None and now - previous < self.window:
            return True
        self._contents[key] = now
        return False

    def _prune(self, now: float) -> None:
        if len(self._messages) + len(self._contents) < 1024:
            return
        self._messages = {
            key: seen for key, seen in self._messages.items() if now - seen < self.window
        }
        self._contents = {
            key: seen for key, seen in self._contents.items() if now - seen < self.window
        }
