"""Команды владельца в личке: только просмотр и изменение системного промпта."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from ..app import App
from ..prompts import DEFAULT_PROMPT

logger = logging.getLogger(__name__)
MAX_PROMPT_CHARS = 8000


class PromptStates(StatesGroup):
    waiting = State()


def build_owner_router(app: App) -> Router:
    router = Router(name="owner")
    router.message.filter(lambda message: message.chat.type == "private")
    router.message.filter(lambda message: message.from_user is not None)
    router.message.filter(lambda message: message.from_user.id == app.config.owner_id)

    @router.message(CommandStart())
    @router.message(Command("help"))
    async def cmd_start(message: Message) -> None:
        username = app.bot_username
        text = (
            "Привет! Я отвечаю на посты в чате канала.\n\n"
            f"Добавь меня (@{username}) в привязанный чат канала (обсуждение) "
            "и выключи privacy mode в @BotFather, иначе я не увижу сообщения.\n\n"
            "Автор: @CMDRillok — https://t.me/CMDRillok\n"
            "Исходный код: https://github.com/CMDRillok/neiro_hryukalka_bot"
        )
        await message.answer(text)

    @router.message(Command("prompt"))
    async def cmd_prompt(message: Message, command: CommandObject) -> None:
        if command.args:
            await _save_prompt(message, command.args)
            return
        prompt = await app.db.get_prompt()
        prefix = "Промпт по умолчанию:" if prompt == DEFAULT_PROMPT else "Текущий промпт:"
        await message.answer(f"{prefix}\n\n{prompt[:4000]}")

    @router.message(Command("setprompt"))
    async def cmd_setprompt(message: Message, state: FSMContext) -> None:
        await state.set_state(PromptStates.waiting)
        await message.answer(
            "Отправь новый системный промпт одним сообщением (можно многострочно).\n"
            "Отменить: /cancel"
        )

    @router.message(Command("resetprompt"))
    async def cmd_resetprompt(message: Message) -> None:
        await app.db.reset_prompt()
        await message.answer("Промпт сброшен на значение по умолчанию.")

    @router.message(Command("cancel"))
    async def cmd_cancel(message: Message, state: FSMContext) -> None:
        if await state.get_state() is None:
            await message.answer("Нечего отменять.")
            return
        await state.clear()
        await message.answer("Ввод промпта отменён.")

    @router.message(Command("status"))
    async def cmd_status(message: Message) -> None:
        server = await app.server.status()
        config = app.config
        prompt = await app.db.get_prompt()
        messages_count = await app.db.count_messages()
        text = (
            f"Модель: {config.model_path.name}\n"
            f"Vision: {'да' if config.vision else 'нет (mmproj не задан)'}\n"
            f"llama-server: {'работает' if server.running else 'остановлен'} "
            f"(порт {config.server.port})\n"
            f"Триггер: {config.bot.trigger}, история: {config.bot.history_depth}\n"
            f"Промпт: {len(prompt)} символов\n"
            f"Сообщений в истории: {messages_count}\n"
            f"Аптайм: {app.uptime}"
        )
        await message.answer(text)

    @router.message(PromptStates.waiting)
    async def save_new_prompt(message: Message, state: FSMContext) -> None:
        if not message.text:
            await message.answer("Нужен текстовый промпт. Можно /cancel.")
            return
        await state.clear()
        await _save_prompt(message, message.text)

    async def _save_prompt(message: Message, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            await message.answer("Промпт пустой — не сохраняю.")
            return
        if len(cleaned) > MAX_PROMPT_CHARS:
            await message.answer(
                f"Слишком длинный промпт: {len(cleaned)} символов, "
                f"максимум {MAX_PROMPT_CHARS}."
            )
            return
        await app.db.set_prompt(cleaned)
        await message.answer(f"Промпт сохранён ({len(cleaned)} символов).")

    return router
