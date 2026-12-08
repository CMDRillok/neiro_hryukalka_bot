"""Клиент OpenAI-совместимого API llama-server, включая картинки."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_THINK_RE = re.compile(r"<think\b[^>]*>.*?</think\s*>", re.IGNORECASE | re.DOTALL)
_THINK_OPEN_RE = re.compile(r"<think\b[^>]*>.*", re.IGNORECASE | re.DOTALL)


class LLMError(RuntimeError):
    """Модель недоступна или вернула ошибку."""


def strip_thinking(text: str) -> str:
    text = _THINK_RE.sub("", text)
    text = _THINK_OPEN_RE.sub("", text)
    return text.strip()


class LLMClient:
    def __init__(self, base_url: str, timeout: float = 300.0) -> None:
        self.base_url = base_url
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout, connect=10.0),
            trust_env=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float,
        top_p: float,
        top_k: int,
        repeat_penalty: float,
        max_tokens: int,
        timeout: float | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": "local",
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "repeat_penalty": repeat_penalty,
            "max_tokens": max_tokens,
            "cache_prompt": True,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        try:
            response = await self._post(payload, timeout)
            if response.status_code == 400 and "enable_thinking" in response.text:
                payload.pop("chat_template_kwargs", None)
                response = await self._post(payload, timeout)
            response.raise_for_status()
            data = response.json()
        except httpx.TimeoutException as exc:
            raise LLMError("Модель не ответила вовремя") from exc
        except httpx.HTTPStatusError as exc:
            snippet = exc.response.text[:500]
            raise LLMError(f"llama-server вернул {exc.response.status_code}: {snippet}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Нет связи с llama-server: {exc}") from exc
        except ValueError as exc:
            raise LLMError("llama-server вернул некорректный JSON") from exc

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Неожиданный ответ llama-server: {str(data)[:300]}") from exc
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return strip_thinking(str(content or ""))

    async def _post(
        self,
        payload: dict[str, Any],
        timeout: float | None,
    ) -> httpx.Response:
        kwargs: dict[str, Any] = {}
        if timeout is not None:
            kwargs["timeout"] = timeout
        return await self._client.post("/v1/chat/completions", json=payload, **kwargs)
