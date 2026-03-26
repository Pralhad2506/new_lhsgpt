"""
LHSGPT - Optimize: Service
Orchestration layer that:
  1. Resolves the correct AI provider via the registry
  2. Optionally extracts text from the uploaded file
  3. Calls the provider and returns a clean result

The service is completely decoupled from HTTP (FastAPI) concerns.
It can be imported and called from any other service, background task,
or CLI script — not just from routes.
"""

from __future__ import annotations

from fastapi import UploadFile

from app.core.config import get_settings
from app.core.logger import logger
from app.optimize.base_provider import OptimizeResult
from app.optimize.file_parser import extract_text_from_file
from app.optimize.providers import get_provider, list_supported_models

settings = get_settings()


class OptimizeService:
    """
    Stateless service — instantiate once per request (or share as singleton).
    All methods are async; no DB dependency (pure AI orchestration).
    """

    # ── Main public method ────────────────────────────────────────────────────

    async def optimize_prompt(
        self,
        prompt: str,
        model: str,
        file: UploadFile | None = None,
    ) -> OptimizeResult:
        """
        Optimize `prompt` using the AI provider that matches `model`.

        Steps
        -----
        1. Validate prompt length.
        2. Resolve provider from model string via registry.
        3. If a file was uploaded, extract its text as context.
        4. Call provider.optimize() → OptimizeResult.
        5. Return result (route will wrap it in ApiResponse).

        Parameters
        ----------
        prompt : str
            The raw user prompt to be optimized.
        model  : str
            Model name or provider alias. Examples:
              "llama-3.3-70b-versatile" → Groq
              "gpt-4o"                  → OpenAI
              "claude-3-5-sonnet-20241022" → Anthropic
              "groq" / "openai" / "anthropic" (uses configured default)
        file   : UploadFile | None
            Optional context file. If supplied, its text content is extracted
            and injected into the optimization prompt.
        """
        # ── 1. Prompt validation ────────────────────────────────────────────
        prompt = prompt.strip()
        if not prompt:
            raise ValueError("Prompt cannot be empty.")
        if len(prompt) > 32_000:
            raise ValueError(
                "Prompt exceeds 32,000 characters. "
                "Please shorten your prompt and try again."
            )

        # ── 2. Resolve provider ─────────────────────────────────────────────
        provider = get_provider(model)
        resolved_model = self._resolve_model_name(model, provider.provider_name)

        logger.info(
            "OptimizeService | provider={p} | model={m} | has_file={f}",
            p=provider.provider_name,
            m=resolved_model,
            f=file is not None,
        )

        # ── 3. Extract file context (optional) ─────────────────────────────
        file_context: str | None = None
        if file and getattr(file, "filename", None) and file.filename.strip():
            file_context = await extract_text_from_file(file)
            logger.info(
                "File context extracted | file={name} | chars={n}",
                name=file.filename,
                n=len(file_context),
            )

        # ── 4. Call provider ────────────────────────────────────────────────
        result = await provider.optimize(
            prompt=prompt,
            model=resolved_model,
            file_context=file_context,
        )

        logger.info(
            "Optimization complete | provider={p} | in={inp} | out={out}",
            p=result.provider,
            inp=result.input_tokens,
            out=result.output_tokens,
        )

        return result

    # ── Utility methods (reusable by other services) ──────────────────────────

    @staticmethod
    def get_supported_models() -> dict:
        """
        Return a map of all providers and their supported / example models.
        Useful for front-end dropdowns or documentation endpoints.
        """
        return list_supported_models()

    @staticmethod
    def _resolve_model_name(model: str, provider_name: str) -> str:
        """
        If the caller passed a bare provider alias ("groq", "openai", "anthropic")
        instead of a real model name, substitute the configured default model.
        """
        aliases = {"groq", "openai", "anthropic"}
        if model.strip().lower() in aliases:
            model_attr = f"{provider_name}_default_model"
            resolved = getattr(settings, model_attr, model)
            logger.debug(
                "Model alias '{alias}' resolved to default '{resolved}'",
                alias=model,
                resolved=resolved,
            )
            return resolved
        return model