"""
LHSGPT - JSON Response: Routes
Exposes two endpoints:
  POST /json-response/process  — BACKEND or FRONTEND mode processing
  GET  /json-response/info     — canonical URL info + mode documentation
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logger import logger
from app.database.session import get_db
from app.utils.helpers import get_local_ip          # ← reuse existing helper
from app.json_response.json_schemas import (
    ApiResponse,
    JsonRequest,
    build_canonical_url,
    build_ip_access_url,
    APP_PROJECT_NAME,
    APP_TYPE_IDENTIFIER,
    AI_KEYWORD,
    DOMAIN_NAME,
)
from app.json_response.json_service import JsonResponseService

settings = get_settings()
router   = APIRouter(prefix="/json-response", tags=["JSON Response"])

# ── Endpoint segments ─────────────────────────────────────────────────────────
_PROCESS_ENDPOINT = "json-response/process"
_SWAGGER_ENDPOINT = "dashboard"


# ── Dependency ────────────────────────────────────────────────────────────────

def get_json_service(db: AsyncSession = Depends(get_db)) -> JsonResponseService:
    """Inject JsonResponseService with an active DB session."""
    return JsonResponseService(db)


# ── POST /json-response/process ───────────────────────────────────────────────

@router.post(
    "/process",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Process a JSON request in BACKEND or FRONTEND mode",
    description="""
Switch between two operating modes via the `payload_data.mode` field
(case-insensitive: `backend`, `BACKEND`, `Backend`, `frontend`, `FRONTEND`, `Frontend`).

---

### BACKEND mode
Requires: `raw_prompt`, `model_provider`
Optional: `model_name`, `file_base64` + `file_name`

**Flow:**
1. `user_ref_no` is fetched from the database for the supplied `user_code`.
2. If `file_base64` + `file_name` are provided, the file is decoded and its
   text is extracted (supports `.txt`, `.md`, `.csv`, `.json`, `.pdf`, `.docx`).
3. The `raw_prompt` is **optimized** by the selected AI provider.
4. The **optimized prompt** is then answered by the same AI provider,
   producing a high-quality, context-aware response.
5. Returns: `user_ref_no`, `optimized_prompt`, `ai_response`,
   `model_provider`, `model_name`, `user_code`, token counts.

---

### FRONTEND mode
Requires: `user_code`, `mode`

**Flow:**
1. `user_ref_no` is fetched from the database for the supplied `user_code`.
2. Local server IP is detected automatically via `get_local_ip()`.
3. An IP-based `access_url` is built dynamically:
   `http://{SERVER_IP}:{PORT}/api/v1/dashboard`
   → **Clicking this URL opens the full project (Swagger UI dashboard).**
4. A canonical LHS URL is also built:
   `https://{DOMAIN}/{APP_TYPE}/{AI_KEYWORD}/{PROJECT}/{ENDPOINT}`
5. Returns: `user_ref_no`, `user_code`, `access_url`, `canonical_url`,
   `server_ip`, `port`.

> **No data is written to the database in either mode.**

---

### Provider / model resolution
| model_provider value              | Resolved provider |
|-----------------------------------|-------------------|
| `groq` / `llama-*` / `mixtral-*`  | Groq              |
| `openai` / `gpt-*` / `o1-*`       | OpenAI            |
| `anthropic` / `claude-*`          | Anthropic         |
""",
)
async def process_json_request(
    body: JsonRequest,
    service: JsonResponseService = Depends(get_json_service),
) -> ApiResponse:
    """
    Route a JSON request to BACKEND (optimize + answer) or
    FRONTEND (IP access URL + canonical URL) handler.
    """
    try:
        result = await service.process(body)
        return ApiResponse(
            success=True,
            message=result.message,
            data=result,
        )

    except ValueError as exc:
        logger.warning(
            "JsonResponse validation error | mode={mode} | err={err}",
            mode=body.payload_data.mode,
            err=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    except ImportError as exc:
        logger.error("JsonResponse missing dependency | {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Server dependency missing: {exc}. Contact the administrator.",
        ) from exc

    except RuntimeError as exc:
        logger.error("JsonResponse provider error | {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        import traceback
        logger.error(
            "JsonResponse unexpected error | type={t} | err={err}\n{tb}",
            t=type(exc).__name__,
            err=str(exc),
            tb=traceback.format_exc(),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc


# ── GET /json-response/info ───────────────────────────────────────────────────

@router.get(
    "/info",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Canonical URL info, IP access URL, and mode documentation",
    description=(
        "Returns all URL structures (IP-based and canonical), "
        "server metadata, and supported mode documentation."
    ),
)
async def json_response_info() -> ApiResponse:
    """
    Return URL structures, server IP, and mode documentation.
    All values are computed dynamically — nothing is hardcoded.
    """
    # Detect server IP dynamically at request time
    server_ip = get_local_ip()
    port      = settings.app_port
    prefix    = settings.api_prefix

    # IP-based URL → opens full project (Swagger UI) when clicked
    ip_access_url = build_ip_access_url(
        ip=server_ip,
        port=port,
        api_prefix=prefix,
        endpoint=_SWAGGER_ENDPOINT,
    )

    # IP-based URL for the process endpoint itself
    ip_process_url = build_ip_access_url(
        ip=server_ip,
        port=port,
        api_prefix=prefix,
        endpoint=_PROCESS_ENDPOINT,
    )

    # Canonical LHS domain-based URL
    canonical_url = build_canonical_url("prompt-process")

    return ApiResponse(
        success=True,
        message="JSON Response endpoint info retrieved.",
        data={
            # ── Server info ────────────────────────────────────────────────
            "server": {
                "ip":         server_ip,
                "port":       port,
                "api_prefix": prefix,
            },

            # ── IP-based URLs (dynamic, network accessible) ────────────────
            "ip_urls": {
                "swagger_dashboard": ip_access_url,     # opens full project
                "process_endpoint":  ip_process_url,    # this endpoint
                "description": (
                    f"Access from any device on the same network. "
                    f"Click swagger_dashboard to open the full project UI."
                ),
            },

            # ── Canonical LHS URL (production domain-based) ────────────────


            # ── Supported modes ────────────────────────────────────────────
            "supported_modes": {
                "BACKEND": {
                    "description": "Optimize prompt via AI then generate a full answer.",
                    "required_fields": [
                        "user_code", "mode", "raw_prompt", "model_provider"
                    ],
                    "optional_fields": [
                        "model_name", "file_base64", "file_name"
                    ],
                    "response_includes": [
                        "user_ref_no", "user_code", "optimized_prompt",
                        "ai_response", "model_provider", "model_name",
                        "input_tokens", "output_tokens", "has_file_context",
                    ],
                },
                "FRONTEND": {
                    "description": (
                        "Fetch user_ref_no and return dynamic IP access URL "
                        "that opens the full project when clicked."
                    ),
                    "required_fields": ["user_code", "mode"],
                    "optional_fields": [],
                    "response_includes": [
                        "user_ref_no", "user_code",
                        "access_url",     # http://IP:PORT/api/v1/docs
                        "canonical_url",  # https://ai.lighthouseindia.com/...
                        "server_ip",
                        "port",
                    ],
                },
            },

            # ── Mode aliases ───────────────────────────────────────────────
            "mode_aliases": [
                "backend", "BACKEND", "Backend",
                "frontend", "FRONTEND", "Frontend",
            ],
        },
    )