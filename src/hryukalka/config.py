"""Загрузка .env и config.yaml, поиск модели и валидация параметров."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRIGGERS = {"posts", "mentions", "all", "random"}


class ConfigError(RuntimeError):
    """Конфигурация некорректна или модель не найдена."""


@dataclass(frozen=True, slots=True)
class ModelConfig:
    path: Path | None = None
    mmproj: Path | None = None
    dirs: tuple[Path, ...] = ()
    prefer: str = ""


@dataclass(frozen=True, slots=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 9933
    ctx_size: int = 8192
    n_gpu_layers: int = 999
    threads: int = 8
    parallel: int = 1
    flash_attn: str = "on"
    cache_type_k: str = "q8_0"
    cache_type_v: str = "q8_0"
    mmproj_offload: bool = True
    image_max_tokens: int = 1024
    jinja: bool = True
    reasoning: str = "off"
    start_timeout: int = 300
    extra_args: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class BotConfig:
    trigger: str = "posts"
    chance: float = 0.3
    cooldown_sec: float = 3.0
    duplicate_window_sec: float = 600.0
    history_depth: int = 10
    max_tokens: int = 512
    temperature: float = 0.7
    top_p: float = 0.9
    top_k: int = 40
    repeat_penalty: float = 1.05
    request_timeout_sec: float = 300.0
    max_images: int = 3
    image_max_side: int = 1280
    max_text_chars: int = 1500
    allowed_chats: tuple[int, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class AppConfig:
    bot_token: str
    owner_id: int
    config_path: Path
    data_dir: Path
    model: ModelConfig
    server: ServerConfig
    bot: BotConfig
    model_path: Path
    mmproj_path: Path | None

    @property
    def base_url(self) -> str:
        return f"http://{self.server.host}:{self.server.port}"

    @property
    def vision(self) -> bool:
        return self.mmproj_path is not None


def _section(raw: dict[str, Any], name: str) -> dict[str, Any]:
    value = raw.get(name) or {}
    if not isinstance(value, dict):
        raise ConfigError(f"Секция {name!r} в config.yaml должна быть словарём")
    return value


def _int(data: dict[str, Any], key: str, default: int) -> int:
    try:
        return int(data.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{key!r} должен быть целым числом") from exc


def _float(data: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(data.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{key!r} должен быть числом") from exc


def _bool(data: dict[str, Any], key: str, default: bool) -> bool:
    value = data.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    raise ConfigError(f"{key!r} должен быть true или false")


def _str(data: dict[str, Any], key: str, default: str) -> str:
    value = data.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key!r} должен быть непустой строкой")
    return value.strip()


def _mode(data: dict[str, Any], key: str, default: str) -> str:
    """on/off/auto; YAML 1.1 превращает on/off в bool, поэтому терпим и bool."""
    value = data.get(key, default)
    if isinstance(value, bool):
        return "on" if value else "off"
    text = str(value).strip().lower()
    if text not in {"on", "off", "auto"}:
        raise ConfigError(f"{key!r} должен быть on, off или auto")
    return text


def _path(value: Any) -> Path:
    path = Path(str(value)).expanduser()
    return path if path.is_absolute() else (PROJECT_ROOT / path)


def _paths(data: dict[str, Any], key: str) -> tuple[Path, ...]:
    value = data.get(key) or []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ConfigError(f"{key!r} должен быть списком путей")
    return tuple(_path(item) for item in value)


def _parse_model(data: dict[str, Any]) -> ModelConfig:
    path = data.get("path")
    mmproj = data.get("mmproj")
    return ModelConfig(
        path=_path(path) if path else None,
        mmproj=_path(mmproj) if mmproj else None,
        dirs=_paths(data, "dirs"),
        prefer=str(data.get("prefer") or ""),
    )


def _parse_server(data: dict[str, Any]) -> ServerConfig:
    extra = data.get("extra_args") or []
    if not isinstance(extra, list) or any(not isinstance(item, str) for item in extra):
        raise ConfigError("server.extra_args должен быть списком строк")
    flash_attn = _mode(data, "flash_attn", "on")
    reasoning = _mode(data, "reasoning", "off")
    return ServerConfig(
        host=str(data.get("host", "127.0.0.1")),
        port=_int(data, "port", 9933),
        ctx_size=_int(data, "ctx_size", 8192),
        n_gpu_layers=_int(data, "n_gpu_layers", 999),
        threads=_int(data, "threads", 8),
        parallel=_int(data, "parallel", 1),
        flash_attn=flash_attn,
        cache_type_k=str(data.get("cache_type_k", "q8_0")),
        cache_type_v=str(data.get("cache_type_v", "q8_0")),
        mmproj_offload=_bool(data, "mmproj_offload", True),
        image_max_tokens=_int(data, "image_max_tokens", 1024),
        jinja=_bool(data, "jinja", True),
        reasoning=reasoning,
        start_timeout=_int(data, "start_timeout", 300),
        extra_args=tuple(extra),
    )


def _parse_bot(data: dict[str, Any]) -> BotConfig:
    trigger = str(data.get("trigger", "posts")).lower()
    if trigger not in TRIGGERS:
        raise ConfigError(f"bot.trigger должен быть одним из: {', '.join(sorted(TRIGGERS))}")
    allowed = data.get("allowed_chats") or []
    if not isinstance(allowed, list):
        raise ConfigError("bot.allowed_chats должен быть списком chat_id")
    try:
        allowed_chats = tuple(int(item) for item in allowed)
    except (TypeError, ValueError) as exc:
        raise ConfigError("bot.allowed_chats должен содержать только числа") from exc
    config = BotConfig(
        trigger=trigger,
        chance=_float(data, "chance", 0.3),
        cooldown_sec=_float(data, "cooldown_sec", 3.0),
        duplicate_window_sec=_float(data, "duplicate_window_sec", 600.0),
        history_depth=_int(data, "history_depth", 10),
        max_tokens=_int(data, "max_tokens", 512),
        temperature=_float(data, "temperature", 0.7),
        top_p=_float(data, "top_p", 0.9),
        top_k=_int(data, "top_k", 40),
        repeat_penalty=_float(data, "repeat_penalty", 1.05),
        request_timeout_sec=_float(data, "request_timeout_sec", 300.0),
        max_images=_int(data, "max_images", 3),
        image_max_side=_int(data, "image_max_side", 1280),
        max_text_chars=_int(data, "max_text_chars", 1500),
        allowed_chats=allowed_chats,
    )
    _validate_bot(config)
    return config


def _validate_bot(config: BotConfig) -> None:
    if not 0.0 <= config.chance <= 1.0:
        raise ConfigError("bot.chance должен быть в диапазоне 0..1")
    if config.cooldown_sec < 0:
        raise ConfigError("bot.cooldown_sec не может быть отрицательным")
    if config.duplicate_window_sec < 0:
        raise ConfigError("bot.duplicate_window_sec не может быть отрицательным")
    if config.history_depth < 0:
        raise ConfigError("bot.history_depth не может быть отрицательным")
    if config.max_tokens < 1:
        raise ConfigError("bot.max_tokens должен быть больше нуля")
    if not 0.0 <= config.temperature <= 3.0:
        raise ConfigError("bot.temperature должен быть в диапазоне 0..3")
    if not 0.0 < config.top_p <= 1.0:
        raise ConfigError("bot.top_p должен быть в диапазоне (0..1]")
    if config.top_k < 0:
        raise ConfigError("bot.top_k не может быть отрицательным")
    if config.repeat_penalty <= 0:
        raise ConfigError("bot.repeat_penalty должен быть больше нуля")
    if config.request_timeout_sec <= 0:
        raise ConfigError("bot.request_timeout_sec должен быть больше нуля")
    if config.max_images < 1:
        raise ConfigError("bot.max_images должен быть больше нуля")
    if config.image_max_side < 128:
        raise ConfigError("bot.image_max_side должен быть не меньше 128")
    if config.max_text_chars < 100:
        raise ConfigError("bot.max_text_chars должен быть не меньше 100")


def _validate_server(config: ServerConfig) -> None:
    if not 1 <= config.port <= 65535:
        raise ConfigError("server.port должен быть в диапазоне 1..65535")
    if config.ctx_size < 512:
        raise ConfigError("server.ctx_size должен быть не меньше 512")
    if config.n_gpu_layers < 0:
        raise ConfigError("server.n_gpu_layers не может быть отрицательным")
    if config.threads < 1:
        raise ConfigError("server.threads должен быть больше нуля")
    if config.parallel < 1:
        raise ConfigError("server.parallel должен быть больше нуля")
    if config.image_max_tokens < 0:
        raise ConfigError("server.image_max_tokens не может быть отрицательным")
    if config.start_timeout < 10:
        raise ConfigError("server.start_timeout должен быть не меньше 10 секунд")


def _find_mmproj(directory: Path) -> Path | None:
    candidates = [
        path
        for path in directory.glob("*.gguf")
        if "mmproj" in path.name.lower() and path.is_file()
    ]
    if not candidates:
        return None

    def rank(path: Path) -> tuple[int, str]:
        name = path.name.lower()
        for index, marker in enumerate(("f16", "bf16", "f32", "q8")):
            if marker in name:
                return index, name
        return len(("f16", "bf16", "f32", "q8")), name

    return sorted(candidates, key=rank)[0]


def _resolve_model(config: ModelConfig) -> tuple[Path, Path | None]:
    if config.path is not None:
        model_path = config.path
        if not model_path.is_file():
            raise ConfigError(
                f"Модель не найдена: {model_path}\n"
                "Скачай её: ./scripts/download-models.sh — или поправь model.path в config.yaml."
            )
        mmproj = config.mmproj
        if mmproj is not None and not mmproj.is_file():
            raise ConfigError(f"mmproj не найден: {mmproj}")
        if mmproj is None:
            mmproj = _find_mmproj(model_path.parent)
        return model_path, mmproj

    if not config.dirs:
        raise ConfigError("Укажи model.path или model.dirs в config.yaml")

    candidates: list[Path] = []
    for directory in config.dirs:
        if not directory.is_dir():
            continue
        candidates.extend(
            path
            for path in directory.rglob("*.gguf")
            if path.is_file() and "mmproj" not in path.name.lower()
        )
    if not candidates:
        raise ConfigError(
            "В model.dirs не найдено ни одного .gguf.\n"
            "Скачай модель: ./scripts/download-models.sh"
        )

    if config.prefer:
        preferred = [path for path in candidates if config.prefer.lower() in path.name.lower()]
        if preferred:
            candidates = preferred
    candidates.sort(key=lambda path: (path.stat().st_size, str(path)), reverse=True)
    model_path = candidates[0]
    return model_path, config.mmproj or _find_mmproj(model_path.parent)


def load_config(path: str | Path | None = None) -> AppConfig:
    load_dotenv(PROJECT_ROOT / ".env")
    load_dotenv()

    raw_path = path or os.getenv("CONFIG_PATH") or "config.yaml"
    config_path = _path(raw_path).resolve()
    if not config_path.is_file():
        raise ConfigError(f"Файл конфигурации не найден: {config_path}")
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Ошибка в config.yaml: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config.yaml должен содержать словарь настроек")

    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or ":" not in token:
        raise ConfigError("BOT_TOKEN не задан. Заполни .env (токен от @BotFather).")
    owner_raw = os.getenv("OWNER_ID", "").strip()
    if not owner_raw.isdigit():
        raise ConfigError("OWNER_ID не задан. Укажи свой Telegram ID в .env.")

    model = _parse_model(_section(raw, "model"))
    server = _parse_server(_section(raw, "server"))
    bot = _parse_bot(_section(raw, "bot"))
    _validate_server(server)
    model_path, mmproj_path = _resolve_model(model)

    return AppConfig(
        bot_token=token,
        owner_id=int(owner_raw),
        config_path=config_path,
        data_dir=PROJECT_ROOT / "data",
        model=model,
        server=server,
        bot=bot,
        model_path=model_path.resolve(),
        mmproj_path=mmproj_path.resolve() if mmproj_path else None,
    )
