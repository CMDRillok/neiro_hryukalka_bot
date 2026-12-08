"""Безопасное форматирование ответа под Telegram HTML."""

from __future__ import annotations

import html
import re

TELEGRAM_LIMIT = 4096

_INTERJECTION_RE = re.compile(r"(?<!\w)(?:На|Ha|Ха)\s*!", re.IGNORECASE)
_ASIDE_RE = re.compile(
    r"[ \t]*[\(\*]*[ \t]*(?:P\.\s*S\.|P\.\s*S[:)]|PS[:.]|Post Scriptum)[ \t]*[^\n]*",
    re.IGNORECASE,
)


def strip_interjections(text: str) -> str:
    """Убирает фирменные восклицания «На!», «Ha!» и «Ха!» из ответа модели."""
    cleaned = _INTERJECTION_RE.sub("", text)
    cleaned = re.sub(r"«\s*»", "", cleaned)
    cleaned = re.sub(r"(?<=\S)[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"[ \t]+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def strip_asides(text: str) -> str:
    """Убирает P.S. и примечания в скобках в конце ответа модели."""
    cleaned = _ASIDE_RE.sub("", text)
    cleaned = re.sub(r"(?m)^[ \t]+$", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def to_html(text: str) -> str:
    """Экранирует текст и аккуратно включает базовый Markdown."""
    text = html.escape(text, quote=False)
    text = re.sub(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", r"<pre>\1</pre>", text, flags=re.DOTALL)
    text = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", text)
    text = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"<i>\1</i>", text)
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"(?m)^#{1,6}\s+", "", text)
    return text.strip()


def split_text(text: str, limit: int = 3800) -> list[str]:
    """Режет длинный ответ по абзацам/строкам, не разрывая слова без нужды."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        candidates = [
            index
            for index in (window.rfind("\n\n"), window.rfind("\n"), window.rfind(". "))
            if index >= limit // 2
        ]
        if candidates:
            cut = max(candidates)
            if window.startswith(". ", cut):
                cut += 1  # точку оставляем в текущем куске
        else:
            space = window.rfind(" ")
            cut = space if space >= limit // 2 else limit
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks
