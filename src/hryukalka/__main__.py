"""Точка входа: hryukalka [--config PATH]."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import fcntl
import logging
import os
import sys
from pathlib import Path
from typing import TextIO

from .config import ConfigError, load_config
from .tg.bot import run


def setup_logging(data_dir) -> None:  # noqa: ANN001
    data_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(formatter)
    root.addHandler(stream)

    file = logging.FileHandler(data_dir / "bot.log", encoding="utf-8")
    file.setFormatter(formatter)
    root.addHandler(file)

    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def acquire_lock(data_dir: Path) -> TextIO | None:
    """Не даёт запустить второй экземпляр бота с той же базой и токеном."""
    data_dir.mkdir(parents=True, exist_ok=True)
    handle = (data_dir / "bot.lock").open("a+", encoding="utf-8")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(f"{os.getpid()}\n")
    handle.flush()
    return handle


def main() -> None:
    parser = argparse.ArgumentParser(description="Telegram-бот для чата канала")
    parser.add_argument("--config", help="путь к config.yaml")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    setup_logging(config.data_dir)
    lock = acquire_lock(config.data_dir)
    if lock is None:
        print(
            "Бот уже запущен (data/bot.lock). Останови другой экземпляр.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    try:
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(run(config))
    finally:
        lock.close()


if __name__ == "__main__":
    main()
