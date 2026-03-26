"""
LHSGPT - Optimize: Anthropic Provider
Calls Anthropic Messages API (/v1/messages) with async httpx.
Anthropic's schema differs from OpenAI: system prompt is a top-level
field, not a role in the messages list.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logger import logger
from app.optimize.base_provider import BaseOptimizeProvider

_ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
_ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider(BaseOptimizeProvider):
    """
    Concrete provider for Anthropic Claude models.
    Handles Anthropic-specific auth header (x-api-key) and
    schema differences (system as top-level field, not a role).
    """

    def __init__(self) -> None:
        self._settings = get_settings()
        self._api_key: str = self._settings.anthropic_api_key

    @property
    def provider_name(self) -> str:
        return "anthropic"

    async def _call_api(
        self,
        messages: list[dict[str, str]],
        model: str,
    ) -> dict[str, Any]:
        """
        POST to Anthropic /v1/messages.
        Note: Anthropic does NOT accept 'system' as a role in messages[].
              It must be the top-level `system` field.
        """
        if not self._api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY is not configured. "
                "Add it to your .env file and restart the server."
            )

        # Anthropic schema: system is top-level, messages contain only user/assistant
        payload: dict[str, Any] = {
            "model": model,
            "system": self._SYSTEM_PROMPT,
            "messages": messages,          # already [{role: "user", content: "..."}]
            "temperature": 0.3,
            "max_tokens": 2048,
        }

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

        logger.info(
            "Anthropic API call | model={model} | messages={n}",
            model=model,
            n=len(messages),
        )

        async with httpx.AsyncClient(timeout=90.0) as client:
            response = await client.post(
                _ANTHROPIC_API_URL,
                json=payload,
                headers=headers,
            )

        if response.status_code != 200:
            logger.error(
                "Anthropic API error | status={status} | body={body}",
                status=response.status_code,
                body=response.text[:500],
            )
            raise RuntimeError(
                f"Anthropic API returned HTTP {response.status_code}: {response.text[:300]}"
            )

        data = response.json()
        # Anthropic returns content as a list of blocks
        content_blocks = data.get("content", [])
        optimized = " ".join(
            block["text"] for block in content_blocks if block.get("type") == "text"
        ).strip()

        usage = data.get("usage", {})

        logger.info(
            "Anthropic API success | model={model} | in={inp} | out={out}",
            model=data.get("model", model),
            inp=usage.get("input_tokens", 0),
            out=usage.get("output_tokens", 0),
        )

        return {
            "optimized_prompt": optimized,
            "model_used": data.get("model", model),
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            "metadata": {
                "stop_reason": data.get("stop_reason"),
                "anthropic_request_id": data.get("id"),
            },
        }