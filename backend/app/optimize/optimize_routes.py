"""
LHSGPT - Optimize: Routes
HTTP layer — accepts multipart/form-data so clients can send both
text fields (prompt, model) and an optional binary file in one request.
No business logic lives here; everything delegates to OptimizeService.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from app.core.config import get_settings
from app.core.logger import logger
from app.optimize.optimize_schemas import ApiResponse, SupportedModelsResponse
from app.optimize.optimize_service import OptimizeService

settings = get_settings()
router = APIRouter(prefix="/optimize", tags=["Prompt Optimization"])

# ── Shared service instance (stateless — safe to share) ───────────────────────
_service = OptimizeService()


# ── POST /optimize  ───────────────────────────────────────────────────────────

@router.post(
    "/",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Optimize a prompt using Groq / OpenAI / Anthropic",
    description="""
Submit a raw prompt (and optionally a context file) to have it optimized
by the selected AI model.

**Provider is auto-detected from the model name:**
- `llama-*`, `mixtral-*`, `gemma-*` → **Groq**
- `gpt-*`, `o1-*`, `o3-*`          → **OpenAI**
- `claude-*`                        → **Anthropic**
- `"groq"` / `"openai"` / `"anthropic"` → uses the configured default model

**File (optional):**  
Upload any `.txt`, `.md`, `.csv`, `.json`, `.pdf`, or `.docx` file.  
Its content will be extracted and injected as context so the optimizer
can produce a more accurate, domain-specific prompt.
""",
)
async def optimize_prompt(
    prompt: Annotated[
        str,
        Form(
            description="The raw prompt to optimize. Required.",
            min_length=1,
            max_length=32_000,
        ),
    ],
    model: Annotated[
        str,
        Form(
            description=(
                "Model name (e.g. 'llama-3.3-70b-versatile', 'gpt-4o', "
                "'claude-3-5-sonnet-20241022') or provider alias "
                "('groq', 'openai', 'anthropic') to use the configured default."
            ),
            min_length=1,
        ),
    ],
    file: UploadFile = File(None),
 # ✅ ONLY HERE,
) -> ApiResponse:
    """
    Optimize a prompt via the appropriate AI provider.
    Returns the enhanced prompt along with token usage metadata.
    """
    try:
        result = await _service.optimize_prompt(
            prompt=prompt,
            model=model,
            file=file,
        )
        return ApiResponse(
            success=True,
            message=(
                f"Prompt optimized successfully using {result.provider} "
                f"({result.model_used})."
            ),
            data={
                "optimized_prompt": result.optimized_prompt,
                "model_used": result.model_used,
                "provider": result.provider,
                "has_file_context": result.has_file_context,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "metadata": result.metadata,
            },
        )

    except ValueError as exc:
        # Client errors (bad prompt, unsupported file, unknown model, …)
        logger.warning("Optimize validation error: {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ImportError as exc:
        # Missing optional dependency (pypdf, python-docx)
        logger.error("Optimize missing dependency | {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Server dependency missing: {exc}. Contact the administrator.",
        ) from exc

    except RuntimeError as exc:
        # Provider HTTP errors (bad API key, rate limit, model unavailable, …)
        logger.error("Optimize provider error: {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        # Always log the full traceback so the real cause is visible in logs
        import traceback
        logger.error(
            "Optimize unexpected error | type={t} | err={err}\n{tb}",
            t=type(exc).__name__,
            err=str(exc),
            tb=traceback.format_exc(),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"{type(exc).__name__}: {exc}",  # real error exposed
        ) from exc

# ── GET /optimize/models  ─────────────────────────────────────────────────────

@router.get(
    "/models",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="List supported AI models / providers",
    description="Returns all supported providers with their default and example model names.",
)
async def list_models() -> ApiResponse:
    """Return a structured map of all supported providers and model examples."""
    try:
        models = _service.get_supported_models()
        return ApiResponse(
            success=True,
            message="Supported providers and models retrieved.",
            data={"providers": models},
        )
    except Exception as exc:
        logger.exception("Error retrieving model list: {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not retrieve model list.",
        ) from exc