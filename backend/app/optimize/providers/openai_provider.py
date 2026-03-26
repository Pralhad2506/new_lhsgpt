"""
LHSGPT - Optimize: OpenAI Provider
Calls OpenAI /v1/chat/completions with async httpx.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logger import logger
from app.optimize.base_provider import BaseOptimizeProvider

_OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"


class OpenAIProvider(BaseOptimizeProvider):
    """
    Concrete provider for OpenAI (GPT-4o, GPT-4-turbo, GPT-3.5-turbo, …).
    """

    def __init__(self) -> None:
        self._settings = get_settings()
        self._api_key: str = self._settings.openai_api_key

    @property
    def provider_name(self) -> str:
        return "openai"

    async def _call_api(
        self,
        messages: list[dict[str, str]],
        model: str,
    ) -> dict[str, Any]:
        """POST to OpenAI /v1/chat/completions."""
        if not self._api_key:
            raise ValueError(
                "OPENAI_API_KEY is not configured. "
                "Add it to your .env file and restart the server."
            )

        full_messages = [
            {"role": "system", "content": self._SYSTEM_PROMPT},
            *messages,
        ]

        payload: dict[str, Any] = {
            "model": model,
            "messages": full_messages,
            "temperature": 0.3,
            "max_tokens": 2048,
        }

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        logger.info(
            "OpenAI API call | model={model} | messages={n}",
            model=model,
            n=len(full_messages),
        )

        async with httpx.AsyncClient(timeout=90.0) as client:
            response = await client.post(
                _OPENAI_API_URL,
                json=payload,
                headers=headers,
            )

        if response.status_code != 200:
            logger.error(
                "OpenAI API error | status={status} | body={body}",
                status=response.status_code,
                body=response.text[:500],
            )
            raise RuntimeError(
                f"OpenAI API returned HTTP {response.status_code}: {response.text[:300]}"
            )

        data = response.json()
        choice = data["choices"][0]
        usage = data.get("usage", {})
        optimized = choice["message"]["content"].strip()

        logger.info(
            "OpenAI API success | model={model} | in={inp} | out={out}",
            model=data.get("model", model),
            inp=usage.get("prompt_tokens", 0),
            out=usage.get("completion_tokens", 0),
        )

        return {
            "optimized_prompt": optimized,
            "model_used": data.get("model", model),
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
            "metadata": {
                "finish_reason": choice.get("finish_reason"),
                "openai_request_id": data.get("id"),
                "system_fingerprint": data.get("system_fingerprint"),
            },
        }