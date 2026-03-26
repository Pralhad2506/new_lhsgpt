"""
LHSGPT - Optimize: Base Provider (Abstract)
═══════════════════════════════════════════════════════════════════════════
Every AI provider (Groq, OpenAI, Anthropic) implements this interface.
The service layer works ONLY against this abstraction — it never knows
which concrete provider it is talking to. Adding a new provider = adding
a new subclass, zero changes to service/routes.

Pattern: Strategy + Template Method
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


# ── Value objects ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class OptimizeResult:
    """
    Immutable result returned by every provider.
    Contains both the optimized prompt and metadata for observability.
    """
    optimized_prompt: str
    model_used: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    has_file_context: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


# ── Abstract base ──────────────────────────────────────────────────────────────

class BaseOptimizeProvider(ABC):
    """
    Abstract base for prompt-optimization providers.

    Subclasses MUST implement:
        - provider_name  (property)
        - _call_api()    (the actual HTTP call to the AI provider)

    Subclasses SHOULD NOT override:
        - optimize()     (the public template-method entry point)
        - _build_messages()
    """

    # ── System prompt injected into every optimization call ────────────────
    _SYSTEM_PROMPT: str = (
        "You are an expert prompt engineer specializing in prompt optimization. "
        "Your task is to rewrite and enhance the user's prompt so it produces "
        "maximally accurate, clear, and effective results from large language models.\n\n"
        "Rules you must follow:\n"
        "1. Preserve the original intent 100% — never change what is being asked.\n"
        "2. Add clarity: remove ambiguity, vagueness, and contradictions.\n"
        "3. Add structure: use numbered steps or sections when it helps.\n"
        "4. Add context cues: specify format, tone, length, persona where appropriate.\n"
        "5. If file context is provided, integrate the key facts from it into the prompt.\n"
        "6. Return ONLY the optimized prompt text. No explanations, no preamble, "
        "no markdown fences — just the improved prompt itself."
    )

    # ── Template method (entry point used by the service) ──────────────────

    async def optimize(
        self,
        prompt: str,
        model: str,
        file_context: str | None = None,
    ) -> OptimizeResult:
        """
        Public entry point called by OptimizeService.
        Builds the message list then delegates to _call_api().
        """
        messages = self._build_messages(prompt, file_context)
        result = await self._call_api(messages=messages, model=model)
        return OptimizeResult(
            optimized_prompt=result["optimized_prompt"],
            model_used=result["model_used"],
            provider=self.provider_name,
            input_tokens=result.get("input_tokens", 0),
            output_tokens=result.get("output_tokens", 0),
            has_file_context=file_context is not None,
            metadata=result.get("metadata", {}),
        )

    # ── Shared message builder ─────────────────────────────────────────────

    def _build_messages(
        self,
        prompt: str,
        file_context: str | None,
    ) -> list[dict[str, str]]:
        """
        Build the conversation list in OpenAI-compatible format.
        File context, when present, is injected as a distinct section so
        the model always knows it is supplementary material, not the prompt.
        """
        if file_context:
            user_content = (
                "=== FILE CONTEXT (use this to enrich the optimized prompt) ===\n"
                f"{file_context.strip()}\n\n"
                "=== ORIGINAL PROMPT TO OPTIMIZE ===\n"
                f"{prompt.strip()}"
            )
        else:
            user_content = (
                "=== ORIGINAL PROMPT TO OPTIMIZE ===\n"
                f"{prompt.strip()}"
            )

        return [{"role": "user", "content": user_content}]

    # ── Abstract interface ─────────────────────────────────────────────────

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Short identifier, e.g. 'groq', 'openai', 'anthropic'."""

    @abstractmethod
    async def _call_api(
        self,
        messages: list[dict[str, str]],
        model: str,
    ) -> dict[str, Any]:
        """
        Make the actual HTTP call to the provider.
        Must return a dict with at least:
            {
                "optimized_prompt": str,
                "model_used": str,
                "input_tokens": int,   # 0 if unavailable
                "output_tokens": int,  # 0 if unavailable
                "metadata": dict,
            }
        """