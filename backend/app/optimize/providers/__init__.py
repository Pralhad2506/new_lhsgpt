"""
LHSGPT - Optimize: Provider Registry
Centralises all provider instantiation. The service (and any future caller)
imports ONLY from here — it never touches concrete provider modules directly.
Adding a new provider = one line in _REGISTRY, zero changes elsewhere.
"""

from __future__ import annotations

from app.core.config import get_settings
from app.core.logger import logger
from app.optimize.base_provider import BaseOptimizeProvider
from app.optimize.providers.groq_provider import GroqProvider
from app.optimize.providers.openai_provider import OpenAIProvider
from app.optimize.providers.anthropic_provider import AnthropicProvider

# ── Registry ───────────────────────────────────────────────────────────────────
# Maps model-name prefix / explicit key → provider class.
# The resolver tries keys in definition order (dict preserves insertion order
# in Python 3.7+), so more-specific prefixes should come first.

_PROVIDER_MAP: dict[str, type[BaseOptimizeProvider]] = {
    # Groq models (prefix: "llama", "mixtral", "gemma", "whisper")
    "llama":    GroqProvider,
    "mixtral":  GroqProvider,
    "gemma":    GroqProvider,
    "whisper":  GroqProvider,
    # OpenAI models
    "gpt":      OpenAIProvider,
    "o1":       OpenAIProvider,
    "o3":       OpenAIProvider,
    # Anthropic models
    "claude":   AnthropicProvider,
}

# Also allow explicit provider names as the model string
_EXPLICIT_PROVIDERS: dict[str, type[BaseOptimizeProvider]] = {
    "groq":      GroqProvider,
    "openai":    OpenAIProvider,
    "anthropic": AnthropicProvider,
}


def get_provider(model: str) -> BaseOptimizeProvider:
    """
    Resolve and instantiate the correct provider for `model`.

    Resolution order:
    1. Exact explicit provider name  ("groq", "openai", "anthropic")
    2. Model-name prefix match       ("llama-…" → Groq, "gpt-…" → OpenAI, …)
    3. Falls back to the configured default for each provider

    Raises ValueError if the model cannot be mapped.
    """
    model_lower = model.strip().lower()

    # Step 1 — explicit provider names
    if model_lower in _EXPLICIT_PROVIDERS:
        settings = get_settings()
        cls = _EXPLICIT_PROVIDERS[model_lower]
        default_model = _default_model_for(cls, settings)
        logger.info(
            "Provider resolved (explicit) | provider={p} | default_model={m}",
            p=model_lower,
            m=default_model,
        )
        return cls()

    # Step 2 — prefix match against model name
    for prefix, cls in _PROVIDER_MAP.items():
        if model_lower.startswith(prefix):
            logger.info(
                "Provider resolved (prefix) | prefix={pfx} | model={m} | provider={p}",
                pfx=prefix,
                m=model,
                p=cls.__name__,
            )
            return cls()

    raise ValueError(
        f"Cannot resolve a provider for model '{model}'. "
        f"Supported prefixes: {list(_PROVIDER_MAP.keys())}. "
        f"Supported explicit names: {list(_EXPLICIT_PROVIDERS.keys())}."
    )


def _default_model_for(cls: type[BaseOptimizeProvider], settings) -> str:
    """Return the configured default model string for a provider class."""
    defaults = {
        GroqProvider:      settings.groq_default_model,
        OpenAIProvider:    settings.openai_default_model,
        AnthropicProvider: settings.anthropic_default_model,
    }
    return defaults.get(cls, "unknown")


def list_supported_models() -> dict[str, dict]:
    """
    Return a structured map of all supported provider → models info.
    Exposed via the GET /optimize/models endpoint.
    """
    settings = get_settings()
    return {
        "groq": {
            "default_model": settings.groq_default_model,

        },
        "openai": {
            "default_model": settings.openai_default_model,
        },
        "anthropic": {
            "default_model": settings.anthropic_default_model,        },
    }