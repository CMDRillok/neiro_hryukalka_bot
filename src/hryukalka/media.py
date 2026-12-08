"""Скачивание картинок из Telegram и подготовка их для модели."""

from __future__ import annotations

import base64
import logging
from io import BytesIO

from aiogram import Bot
from aiogram.types import Document, Message, PhotoSize
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 15 * 1024 * 1024


def _image_file(message: Message) -> PhotoSize | Document | None:
    if message.photo:
        return message.photo[-1]
    document = message.document
    if (
        document is not None
        and (document.mime_type or "").startswith("image/")
        and (document.file_size or 0) <= MAX_FILE_BYTES
    ):
        return document
    return None


def has_image(message: Message) -> bool:
    return _image_file(message) is not None


def media_key(message: Message) -> str:
    """Стабильный идентификатор картинки для защиты от повторов."""
    file = _image_file(message)
    if file is None:
        return ""
    return getattr(file, "file_unique_id", "") or ""


def to_data_url(raw: bytes, max_side: int) -> str:
    try:
        image = Image.open(BytesIO(raw))
        image = ImageOps.exif_transpose(image)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"не удалось открыть картинку: {exc}") from exc

    if image.mode not in {"RGB", "L"}:
        image = image.convert("RGB")
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=85, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


async def collect_images(
    bot: Bot,
    messages: list[Message],
    *,
    max_images: int,
    max_side: int,
) -> list[str]:
    urls: list[str] = []
    for message in messages:
        if len(urls) >= max_images:
            break
        file = _image_file(message)
        if file is None:
            continue
        buffer = BytesIO()
        try:
            await bot.download(file, destination=buffer, timeout=60)
            urls.append(to_data_url(buffer.getvalue(), max_side))
        except Exception as exc:  # noqa: BLE001 - одна битая картинка не должна ломать ответ
            logger.warning("Не удалось подготовить картинку: %s", exc)
    return urls
