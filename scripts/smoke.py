#!/usr/bin/env python3
"""Проверка модели без Telegram: текстовый и визуальный запрос.

Запуск (из корня проекта):
    .venv/bin/python scripts/smoke.py --image /path/to/photo.jpg
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from hryukalka.config import ConfigError, load_config
from hryukalka.llm import LLMClient
from hryukalka.media import to_data_url
from hryukalka.server import LlamaServer, ServerError


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, help="картинка для проверки vision")
    args = parser.parse_args()

    try:
        config = load_config()
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        return 1

    server = LlamaServer(config)
    client = LLMClient(config.base_url, timeout=config.bot.request_timeout_sec)
    try:
        try:
            await server.start()
        except ServerError as exc:
            print(f"llama-server не запустился:\n{exc}", file=sys.stderr)
            return 1

        print(f"Модель: {config.model_path.name}")
        print(f"Vision: {'да' if config.vision else 'нет'}")
        params = {
            "temperature": config.bot.temperature,
            "top_p": config.bot.top_p,
            "top_k": config.bot.top_k,
            "repeat_penalty": config.bot.repeat_penalty,
            "max_tokens": 160,
        }

        answer = await client.complete(
            [
                {"role": "system", "content": "Отвечай кратко, по-русски."},
                {"role": "user", "content": "Привет! Скажи одним предложением, что ты умеешь."},
            ],
            **params,
        )
        print(f"\nТекст: {answer}")

        if args.image:
            if not config.vision:
                print("\nКартинку пропускаю: mmproj не найден.")
            else:
                raw = args.image.read_bytes()
                data_url = to_data_url(raw, config.bot.image_max_side)
                answer = await client.complete(
                    [
                        {"role": "system", "content": "Отвечай кратко, по-русски."},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": "Что на этой картинке? Ответь кратко."},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                        },
                    ],
                    **params,
                )
                print(f"\nКартинка: {answer}")

        return 0
    finally:
        await client.aclose()
        await server.stop()
        await server.aclose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
