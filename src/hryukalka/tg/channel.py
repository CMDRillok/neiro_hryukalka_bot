"""Обработка постов канала и комментариев в привязанном чате."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import Message, ReplyParameters

from ..app import App
from ..dedup import normalize_text
from ..media import collect_images, has_image, media_key
from ..prompts import BEHAVIOR_RULES
from ..render import split_text, strip_asides, strip_interjections, to_html

logger = logging.getLogger(__name__)

ALBUM_DELAY = 1.2


def _author(message: Message) -> str:
    if message.sender_chat is not None and message.sender_chat.title:
        return message.sender_chat.title
    if message.from_user is not None:
        return message.from_user.full_name
    return "Аноним"


def _author_id(message: Message) -> int:
    if message.sender_chat is not None:
        return message.sender_chat.id
    if message.from_user is not None:
        return message.from_user.id
    return 0


def _is_ignored_sender(message: Message) -> bool:
    """Игнорируем реальных ботов, но не сообщения от имени канала или анонимного админа.

    У таких сообщений заполнен sender_chat, а в from_user лежит служебный
    бот-отправитель (Channel_Bot / GroupAnonymousBot).
    """
    return (
        message.from_user is not None
        and message.from_user.is_bot
        and message.sender_chat is None
        and not bool(getattr(message, "is_automatic_forward", False))
    )


def _history_without_repeats(history: list, current_text: str) -> list:
    """Убирает из истории прошлые пары с тем же вопросом, чтобы модель не копировала ответ."""
    target = normalize_text(current_text)
    if not target:
        return history
    filtered: list = []
    skip_assistant = False
    for item in history:
        if item.role == "user" and normalize_text(item.text) == target:
            skip_assistant = True
            continue
        if skip_assistant and item.role == "assistant":
            skip_assistant = False
            continue
        skip_assistant = False
        filtered.append(item)
    return filtered


def _body(message: Message) -> str:
    return (message.text or message.caption or "").strip()


def _entity_mentions(message: Message, bot: Bot, username: str) -> bool:
    text = message.text or message.caption or ""
    entities = list(message.entities or []) + list(message.caption_entities or [])
    expected = f"@{username.casefold()}" if username else ""
    for entity in entities:
        if entity.type == "text_mention" and entity.user is not None:
            if entity.user.id == bot.id:
                return True
        elif entity.type == "mention" and expected:
            try:
                fragment = entity.extract_from(text)
            except (TypeError, ValueError):
                continue
            if fragment.casefold() == expected:
                return True
    return False


def _is_mention(message: Message, bot: Bot, username: str) -> bool:
    reply = message.reply_to_message
    if reply is not None and reply.from_user is not None and reply.from_user.id == bot.id:
        return True
    if _entity_mentions(message, bot, username):
        return True
    haystack = _body(message).lower()
    return bool(username) and f"@{username.lower()}" in haystack


def _should_answer(app: App, message: Message, mention: bool) -> bool:
    trigger = app.config.bot.trigger
    is_post = bool(getattr(message, "is_automatic_forward", False))
    if is_post:
        if trigger in {"posts", "all"}:
            return True
        if trigger == "random":
            return random.random() < app.config.bot.chance
        return mention
    if mention:
        return True
    return trigger == "all"


def build_channel_router(app: App) -> Router:
    router = Router(name="channel")
    bot = app.bot
    config = app.config

    albums: dict[tuple[int, str], list[Message]] = {}
    album_tasks: dict[tuple[int, str], asyncio.Task[None]] = {}

    @router.channel_post()
    async def on_channel_post(message: Message) -> None:
        logger.info(
            "Пост в канале %s (id=%s). Отвечать нужно в привязанном чате обсуждения.",
            message.chat.title or message.chat.id,
            message.chat.id,
        )

    @router.message()
    async def on_message(message: Message) -> None:
        if message.chat.type not in {"group", "supergroup"}:
            return
        if not app.chat_allowed(message.chat.id):
            return
        text = _body(message)
        is_post = bool(getattr(message, "is_automatic_forward", False))
        sender_chat = message.sender_chat
        logger.info(
            "Входящее: chat=%s type=%s msg=%s from=%s bot=%s sender_chat=%s post=%s text=%r",
            message.chat.id,
            message.chat.type,
            message.message_id,
            _author(message),
            bool(message.from_user and message.from_user.is_bot),
            (sender_chat.title or sender_chat.id) if sender_chat else "-",
            is_post,
            text[:200],
        )
        # Автопересланные посты канала и сообщения от имени канала/анонимного
        # админа приходят со служебным ботом в from_user, но с заполненным
        # sender_chat. Их обрабатываем, а обычных ботов игнорируем.
        if _is_ignored_sender(message):
            logger.info(
                "Игнорирую сообщение бота: chat=%s msg=%s from=%s",
                message.chat.id,
                message.message_id,
                _author(message),
            )
            return
        if text.startswith("/") and not is_post:
            return
        if not text and not has_image(message):
            return

        if app.dedup.seen_message(message.chat.id, message.message_id):
            logger.info(
                "Пропускаю повторную доставку: chat=%s msg=%s",
                message.chat.id,
                message.message_id,
            )
            return

        mention = _is_mention(message, bot, app.bot_username)
        if not _should_answer(app, message, mention):
            logger.debug("Триггер не совпал: chat=%s msg=%s", message.chat.id, message.message_id)
            return

        if message.media_group_id:
            key = (message.chat.id, message.media_group_id)
            albums[key].append(message)
            if key not in album_tasks:
                album_tasks[key] = asyncio.create_task(_flush_album(key))
            return
        await _process([message], mention=mention)

    async def _flush_album(key: tuple[int, str]) -> None:
        await asyncio.sleep(ALBUM_DELAY)
        messages = albums.pop(key, [])
        album_tasks.pop(key, None)
        if not messages:
            return
        mention = any(_is_mention(item, bot, app.bot_username) for item in messages)
        await _process(messages, mention=mention)

    async def _process(messages: list[Message], *, mention: bool) -> None:
        if not messages:
            return
        first = messages[0]
        chat_id = first.chat.id
        is_post = bool(getattr(first, "is_automatic_forward", False))

        if not is_post:
            last = app.last_reply.get(chat_id, 0.0)
            if time.monotonic() - last < config.bot.cooldown_sec:
                return

        body = "\n\n".join(part for part in (_body(item) for item in messages) if part)
        if app.bot_username:
            body = body.replace(f"@{app.bot_username}", "").replace(
                f"@{app.bot_username.lower()}", ""
            ).strip()

        dedup_text = body or f"[media:{media_key(first)}]"
        if app.dedup.seen_content(chat_id, _author_id(first), dedup_text):
            logger.info(
                "Пропускаю повтор текста: chat=%s author=%s text=%r",
                chat_id,
                _author(first),
                dedup_text[:200],
            )
            return

        image_urls: list[str] = []
        if config.vision:
            image_urls = await collect_images(
                bot,
                messages,
                max_images=config.bot.max_images,
                max_side=config.bot.image_max_side,
            )
        if not body and not image_urls:
            return

        prompt_text = body or "Прокомментируй это изображение."
        author = _author(first)
        history = await app.db.history(chat_id, config.bot.history_depth)
        history = _history_without_repeats(history, prompt_text)
        stored = body or "[изображение]"
        await app.db.add_message(chat_id, first.message_id, "user", author, stored)
        logger.info(
            "Обрабатываю: chat=%s msg=%s author=%s post=%s images=%s history=%s text=%r",
            chat_id,
            first.message_id,
            author,
            is_post,
            len(image_urls),
            len(history),
            prompt_text[:200],
        )

        system_prompt = f"{await app.db.get_prompt()}\n\n{BEHAVIOR_RULES}"
        chat_messages: list[dict] = [{"role": "system", "content": system_prompt}]
        for item in history:
            text = item.text[: config.bot.max_text_chars]
            if item.role == "assistant":
                chat_messages.append({"role": "assistant", "content": text})
            else:
                chat_messages.append({"role": "user", "content": f"{item.author}: {text}"})

        current_text = f"{author}: {prompt_text}"
        if image_urls:
            parts: list[dict] = [{"type": "text", "text": current_text}]
            parts.extend(
                {"type": "image_url", "image_url": {"url": url}} for url in image_urls
            )
            chat_messages.append({"role": "user", "content": parts})
        else:
            chat_messages.append({"role": "user", "content": current_text})

        async with app.chat_locks[chat_id], app.semaphore:
            typing = asyncio.create_task(_keep_typing(chat_id))
            try:
                answer = await app.llm.complete(
                    chat_messages,
                    temperature=config.bot.temperature,
                    top_p=config.bot.top_p,
                    top_k=config.bot.top_k,
                    repeat_penalty=config.bot.repeat_penalty,
                    max_tokens=config.bot.max_tokens,
                    timeout=config.bot.request_timeout_sec,
                )
            except Exception as exc:  # noqa: BLE001 - ошибка модели не должна ронять polling
                logger.exception("Не удалось получить ответ модели")
                await app.notify_owner(
                    f"Ошибка модели в чате {chat_id}: {exc}", throttle=300
                )
                if mention:
                    with contextlib.suppress(Exception):
                        await bot.send_message(
                            chat_id,
                            "Не получилось ответить: модель сейчас недоступна.",
                            reply_parameters=ReplyParameters(
                                message_id=first.message_id,
                                allow_sending_without_reply=True,
                            ),
                        )
                return
            finally:
                typing.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await typing

        answer = strip_asides(strip_interjections(answer.strip()))
        if not answer:
            logger.warning("Модель вернула пустой ответ в чате %s", chat_id)
            return

        sent_ids = await _send_reply(first, answer)
        await app.db.add_message(
            chat_id,
            sent_ids[0] if sent_ids else None,
            "assistant",
            app.bot_username,
            answer,
        )
        await app.db.trim(chat_id, keep=config.bot.history_depth)
        app.last_reply[chat_id] = time.monotonic()

    async def _keep_typing(chat_id: int) -> None:
        while True:
            with contextlib.suppress(Exception):
                await bot.send_chat_action(chat_id, "typing")
            await asyncio.sleep(4.0)

    async def _send_reply(first: Message, answer: str) -> list[int]:
        sent_ids: list[int] = []
        for chunk in split_text(answer):
            html = to_html(chunk)
            reply = ReplyParameters(
                message_id=first.message_id,
                allow_sending_without_reply=True,
            )
            try:
                result = await bot.send_message(
                    first.chat.id, html, reply_parameters=reply, parse_mode="HTML"
                )
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after)
                result = await bot.send_message(
                    first.chat.id, html, reply_parameters=reply, parse_mode="HTML"
                )
            except TelegramBadRequest:
                result = await bot.send_message(first.chat.id, chunk, reply_parameters=reply)
            sent_ids.append(result.message_id)
            logger.info(
                "Отправил ответ: chat=%s reply_to=%s message_id=%s chunk=%s",
                first.chat.id,
                first.message_id,
                result.message_id,
                len(chunk),
            )
        return sent_ids

    return router
