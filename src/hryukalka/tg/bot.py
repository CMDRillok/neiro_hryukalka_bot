"""Сборка и запуск Telegram-бота."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage

from ..app import App
from ..config import AppConfig
from ..db import Database
from ..dedup import DedupCache
from ..llm import LLMClient
from ..server import LlamaServer, ServerError
from .channel import build_channel_router
from .owner import build_owner_router

logger = logging.getLogger(__name__)


async def run(config: AppConfig) -> None:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    bot = Bot(config.bot_token, default=DefaultBotProperties(parse_mode=None))
    db = Database(config.data_dir / "bot.db")
    server = LlamaServer(config)
    llm = LLMClient(config.base_url, timeout=config.bot.request_timeout_sec)

    await db.connect()
    try:
        me = await bot.get_me()
        app = App(
            config=config,
            bot=bot,
            db=db,
            llm=llm,
            server=server,
            bot_username=me.username or "",
            dedup=DedupCache(config.bot.duplicate_window_sec),
        )
        logger.info("Бот @%s, модель %s", app.bot_username, config.model_path.name)
        if not config.vision:
            logger.warning("mmproj не найден: картинки будут игнорироваться")
        privacy = getattr(me, "can_read_all_group_messages", None)
        if privacy is False:
            logger.warning(
                "Privacy mode включён: в группах бот увидит только команды и упоминания. "
                "Выключи его в @BotFather (/setprivacy → Disable) и пере-добавь бота."
            )
        if getattr(me, "can_join_groups", True) is False:
            logger.warning("Боту запрещено вступать в группы (@BotFather → /setjoingroups).")

        server_ready = True
        try:
            await server.start()
        except ServerError as exc:
            server_ready = False
            logger.error("llama-server не запустился: %s", exc)
            await app.notify_owner(f"llama-server не запустился:\n{exc}")

        dispatcher = Dispatcher(storage=MemoryStorage())
        dispatcher.include_router(build_owner_router(app))
        dispatcher.include_router(build_channel_router(app))

        status = "запущен" if server_ready else "запущен без модели (см. лог)"
        if privacy is False:
            privacy_hint = (
                "\n⚠️ Privacy mode включён — выключи /setprivacy в @BotFather "
                "и пере-добавь бота."
            )
        elif privacy is True:
            privacy_hint = "\nPrivacy mode выключен — можно добавлять в чат канала."
        else:
            privacy_hint = ""
        try:
            await bot.send_message(
                config.owner_id,
                f"Бот {status}.\n"
                f"Модель: {config.model_path.name}\n"
                f"Vision: {'да' if config.vision else 'нет'}\n"
                f"Добавь меня в чат канала.{privacy_hint}",
            )
        except Exception as exc:  # noqa: BLE001 - владелец мог ещё не нажать /start
            logger.info("Не удалось отправить приветствие владельцу: %s", exc)

        await dispatcher.start_polling(
            bot,
            allowed_updates=dispatcher.resolve_used_update_types(),
        )
    finally:
        logger.info("Останавливаюсь...")
        await llm.aclose()
        await server.stop()
        await server.aclose()
        await db.close()
        await bot.session.close()
