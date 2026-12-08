"""Управление процессом llama-server: запуск с mmproj, health-check, остановка."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import AppConfig

logger = logging.getLogger(__name__)

STOP_TIMEOUT = 30.0


class ServerError(RuntimeError):
    """llama-server не запустился, упал или порт занят."""


@dataclass(frozen=True, slots=True)
class ServerStatus:
    pid: int | None
    healthy: bool
    port: int
    model_path: Path | None

    @property
    def running(self) -> bool:
        return self.healthy or self.pid is not None


def build_command(config: AppConfig) -> list[str]:
    server = config.server
    command = [
        "llama-server",
        "--model",
        str(config.model_path),
        "--alias",
        "hryukalka",
        "--host",
        server.host,
        "--port",
        str(server.port),
        "--ctx-size",
        str(server.ctx_size),
        "--n-gpu-layers",
        str(server.n_gpu_layers),
        "--threads",
        str(server.threads),
        "--parallel",
        str(server.parallel),
        "--flash-attn",
        server.flash_attn,
        "--cache-type-k",
        server.cache_type_k,
        "--cache-type-v",
        server.cache_type_v,
        "--reasoning",
        server.reasoning,
        "--no-webui",
    ]
    if server.image_max_tokens > 0:
        command.extend(["--image-max-tokens", str(server.image_max_tokens)])
    command.append("--jinja" if server.jinja else "--no-jinja")
    if config.mmproj_path is not None:
        command.extend(["--mmproj", str(config.mmproj_path)])
        command.append("--mmproj-offload" if server.mmproj_offload else "--no-mmproj-offload")
    command.extend(server.extra_args)
    return command


class LlamaServer:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.data_dir = config.data_dir
        self.pid_path = self.data_dir / "llama-server.pid"
        self.log_path = self.data_dir / "llama-server.log"
        self._proc: subprocess.Popen[bytes] | None = None
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=3.0),
            trust_env=False,
        )
        self.data_dir.mkdir(parents=True, exist_ok=True)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _read_pid(self) -> int | None:
        try:
            raw = self.pid_path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return int(raw) if raw.isdigit() else None

    def _write_pid(self, pid: int) -> None:
        self.pid_path.write_text(f"{pid}\n", encoding="utf-8")

    def _remove_pid(self) -> None:
        with contextlib.suppress(OSError):
            self.pid_path.unlink()

    @staticmethod
    def _alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True

    def _is_our_process(self, pid: int) -> bool:
        try:
            raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            return False
        args = [part for part in raw.split(b"\x00") if part]
        has_binary = any(b"llama-server" in arg for arg in args)
        has_port = str(self.config.server.port).encode() in args
        return has_binary and has_port

    async def health(self, timeout: float = 2.0) -> bool:
        try:
            response = await self._client.get(f"{self.config.base_url}/health", timeout=timeout)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def current_model(self) -> Path | None:
        try:
            response = await self._client.get(f"{self.config.base_url}/props", timeout=3.0)
            if response.status_code != 200:
                return None
            raw = response.json().get("model_path")
            return Path(raw).resolve() if raw else None
        except (httpx.HTTPError, ValueError, OSError):
            return None

    async def status(self) -> ServerStatus:
        pid = self._read_pid()
        if pid is not None and not self._alive(pid):
            pid = None
            self._remove_pid()
        return ServerStatus(
            pid=pid,
            healthy=await self.health(),
            port=self.config.server.port,
            model_path=await self.current_model() if pid else None,
        )

    def log_tail(self, lines: int = 80) -> str:
        try:
            content = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return "\n".join(content.splitlines()[-lines:])

    async def start(self) -> None:
        if await self.health():
            current = await self.current_model()
            expected = self.config.model_path.resolve()
            if current is None or current == expected:
                logger.info(
                    "Использую уже запущенный llama-server на порту %s",
                    self.config.server.port,
                )
                return
            raise ServerError(
                f"Порт {self.config.server.port} занят llama-server с другой моделью:\n"
                f"{current}\nОстанови его или поменяй server.port в config.yaml."
            )

        pid = self._read_pid()
        if pid is not None and self._alive(pid) and self._is_our_process(pid):
            self._terminate(pid)
            self._remove_pid()

        command = build_command(self.config)
        header = (
            f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n"
            f"$ {shlex.join(command)}\n"
        )
        try:
            log = self.log_path.open("ab", buffering=0)
        except OSError as exc:
            raise ServerError(f"Не удалось открыть лог {self.log_path}: {exc}") from exc
        try:
            log.write(header.encode("utf-8"))
            try:
                proc = subprocess.Popen(  # noqa: S603 - команда собирается нами
                    command,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except FileNotFoundError as exc:
                raise ServerError("Не найден llama-server. Установи llama.cpp.") from exc
            except OSError as exc:
                raise ServerError(f"Не удалось запустить llama-server: {exc}") from exc
        finally:
            log.close()

        self._proc = proc
        self._write_pid(proc.pid)
        logger.info("llama-server запущен (pid %s), ждём загрузку модели", proc.pid)

        deadline = time.monotonic() + self.config.server.start_timeout
        while time.monotonic() < deadline:
            code = proc.poll()
            if code is not None:
                self._remove_pid()
                self._proc = None
                raise ServerError(
                    f"llama-server завершился с кодом {code}.\n{self.log_tail(1800)}"
                )
            if await self.health(timeout=2.0):
                logger.info("llama-server готов (pid %s)", proc.pid)
                return
            await asyncio.sleep(1.0)

        self._terminate(proc.pid)
        self._remove_pid()
        self._proc = None
        raise ServerError(
            f"llama-server не стал готов за {self.config.server.start_timeout} с.\n"
            f"{self.log_tail(1800)}"
        )

    def _terminate(self, pid: int) -> None:
        with contextlib.suppress(OSError):
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        deadline = time.monotonic() + STOP_TIMEOUT
        while time.monotonic() < deadline:
            if not self._alive(pid):
                return
            time.sleep(0.2)
        with contextlib.suppress(OSError):
            os.killpg(os.getpgid(pid), signal.SIGKILL)

    async def stop(self) -> None:
        pid = self._read_pid()
        proc = self._proc
        self._proc = None
        if pid is None:
            return
        logger.info("Останавливаю llama-server (pid %s)", pid)
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(OSError):
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            for _ in range(int(STOP_TIMEOUT / 0.2)):
                if proc.poll() is not None:
                    break
                await asyncio.sleep(0.2)
            if proc.poll() is None:
                with contextlib.suppress(OSError):
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        elif self._alive(pid):
            self._terminate(pid)
        self._remove_pid()
