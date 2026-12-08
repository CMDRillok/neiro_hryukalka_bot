"""Быстрые проверки логики без Telegram и без модели."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from hryukalka.config import (
    AppConfig,
    BotConfig,
    ConfigError,
    ModelConfig,
    ServerConfig,
    _parse_bot,
    _parse_server,
)
from hryukalka.db import Database
from hryukalka.llm import strip_thinking
from hryukalka.media import to_data_url
from hryukalka.render import split_text, to_html
from hryukalka.server import build_command


def test_imports() -> None:
    import hryukalka.__main__  # noqa: F401
    import hryukalka.app  # noqa: F401
    import hryukalka.tg.bot  # noqa: F401
    import hryukalka.tg.channel  # noqa: F401
    import hryukalka.tg.owner  # noqa: F401


def test_to_html_escapes_and_formats() -> None:
    assert to_html("<b>привет</b>") == "&lt;b&gt;привет&lt;/b&gt;"
    assert to_html("**жирный** и `код`") == "<b>жирный</b> и <code>код</code>"
    assert to_html("[ссылка](https://example.com)") == '<a href="https://example.com">ссылка</a>'
    assert to_html("# Заголовок") == "Заголовок"


def test_split_text_keeps_chunks_under_limit() -> None:
    text = ("Первое предложение. " * 40).strip()
    chunks = split_text(text, limit=120)
    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)
    assert " ".join(chunks).split() == text.split()


def test_strip_thinking() -> None:
    assert strip_thinking("до <think>рассуждение</think> после") == "до  после"
    assert strip_thinking("<think>незакрытое рассуждение") == ""
    assert strip_thinking("обычный ответ") == "обычный ответ"


def test_to_data_url_resizes() -> None:
    buffer = BytesIO()
    Image.new("RGB", (800, 400), "red").save(buffer, format="PNG")
    url = to_data_url(buffer.getvalue(), max_side=200)
    assert url.startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(url.split(",", 1)[1])
    image = Image.open(BytesIO(raw))
    assert max(image.size) <= 200


def test_to_data_url_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        to_data_url(b"not an image", max_side=100)


def test_server_yaml_on_off_booleans() -> None:
    config = _parse_server({"flash_attn": True, "reasoning": False})
    assert config.flash_attn == "on"
    assert config.reasoning == "off"


def test_server_rejects_unknown_mode() -> None:
    with pytest.raises(ConfigError):
        _parse_server({"flash_attn": "maybe"})


def test_bot_validation() -> None:
    with pytest.raises(ConfigError):
        _parse_bot({"trigger": "sometimes"})
    with pytest.raises(ConfigError):
        _parse_bot({"chance": 2})
    with pytest.raises(ConfigError):
        _parse_bot({"duplicate_window_sec": -1})
    config = _parse_bot({"allowed_chats": [1, "-100500"]})
    assert config.allowed_chats == (1, -100500)
    assert config.duplicate_window_sec == 600.0


def test_build_command_includes_mmproj(tmp_path: Path) -> None:
    model = tmp_path / "model.gguf"
    mmproj = tmp_path / "mmproj-F16.gguf"
    model.write_bytes(b"x")
    mmproj.write_bytes(b"x")
    config = AppConfig(
        bot_token="1:token",
        owner_id=1,
        config_path=tmp_path / "config.yaml",
        data_dir=tmp_path / "data",
        model=ModelConfig(),
        server=ServerConfig(port=9999, extra_args=("--no-mmap",)),
        bot=BotConfig(),
        model_path=model,
        mmproj_path=mmproj,
    )
    command = build_command(config)
    assert command[0] == "llama-server"
    assert command[command.index("--port") + 1] == "9999"
    assert command[command.index("--mmproj") + 1] == str(mmproj)
    assert "--mmproj-offload" in command
    assert command[-1] == "--no-mmap"


async def test_database_prompt_and_history(tmp_path: Path) -> None:
    db = Database(tmp_path / "bot.db")
    await db.connect()
    try:
        assert "Дэйва Мастейна" in await db.get_prompt()
        await db.set_prompt("  новый промпт  ")
        assert await db.get_prompt() == "новый промпт"
        await db.reset_prompt()
        assert "Megadeth" in await db.get_prompt()

        for index in range(5):
            await db.add_message(1, index, "user", "Аня", f"сообщение {index}")
        history = await db.history(1, 3)
        assert [item.text for item in history] == [
            "сообщение 2",
            "сообщение 3",
            "сообщение 4",
        ]
        await db.add_message(2, 10, "user", "Боря", "другой чат")
        assert await db.count_messages() == 6

        await db.trim(1, keep=2)
        assert [item.text for item in await db.history(1, 10)] == [
            "сообщение 3",
            "сообщение 4",
        ]
    finally:
        await db.close()
