"""
LHSGPT - Session Management: Routes
═══════════════════════════════════════════════════════════════════════
All HTTP endpoints for browser-tab session lifecycle.

Endpoint map
────────────
POST   /session/create                     Create a new tab session
POST   /session/{session_id}/process       Run/re-run AI on a session
GET    /session/{session_id}               Get full session detail
PATCH  /session/{session_id}/close         Close / deactivate a session
DELETE /session/{session_id}               Hard-delete a session
GET    /session/                           Paginated list (admin)
GET    /session/user/{user_code}           All sessions for a user
POST   /session/admin/expire               Expire stale sessions (admin)
GET    /session/health                     Module health check
═══════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logger import logger
from app.database.session import get_db
from app.session.session_schemas import (
    ApiResponse,
    CloseSessionRequest,
    CreateSessionRequest,
    ProcessSessionRequest,
)
from app.session.session_services import SessionService

router = APIRouter(prefix="/session", tags=["Session Management"])


# ── Dependency ────────────────────────────────────────────────────────────────

def get_session_service(db: AsyncSession = Depends(get_db)) -> SessionService:
    """Inject SessionService with an active DB session."""
    return SessionService(db)


# ── Error helper ──────────────────────────────────────────────────────────────

def _handle_error(exc: Exception, context: str) -> None:
    """
    Central error translator — keeps route handlers clean.
    Raises the appropriate HTTPException for every exception type.
    """
    if isinstance(exc, ValueError):
        logger.warning("{ctx} | validation error: {e}", ctx=context, e=str(exc))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    if isinstance(exc, ImportError):
        logger.error("{ctx} | missing dependency: {e}", ctx=context, e=str(exc))
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Server dependency missing: {exc}. Contact the administrator.",
        ) from exc

    if isinstance(exc, RuntimeError):
        logger.error("{ctx} | provider error: {e}", ctx=context, e=str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    import traceback
    logger.error(
        "{ctx} | unexpected error | type={t} | err={e}\n{tb}",
        ctx=context,
        t=type(exc).__name__,
        e=str(exc),
        tb=traceback.format_exc(),
    )
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"{type(exc).__name__}: {exc}",
    ) from exc


# ══════════════════════════════════════════════════════════════════════════════
# POST /session/create
# ══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/create",
    response_model=ApiResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new browser-tab session",
    description="""
Creates a new session record tied to one browser tab.

**Each tab gets its own `session_id` (UUID).**  
Switching tabs = using a different `session_id`. The server never
mixes data between sessions.

---
### BACKEND mode
Required: `user_code`, `mode`, `model_provider`  
Optional: `raw_prompt`, `model_name`, `file_base64` + `file_name`

- If `raw_prompt` is supplied at creation, the AI pipeline runs immediately
  (optimize → answer) and results are stored in the session.
- If omitted, create the session first, then call
  `POST /session/{session_id}/process` with the prompt later.
- File is decoded from base64, text extracted, stored in DB
  (no raw bytes persisted).

---
### FRONTEND mode
Required: `user_code`, `mode`

- `user_ref_no` is resolved from DB.
- A canonical AI URL is generated and returned.

---
### `user_ref_no` resolution
Never supplied by the client — always fetched from the `payloads` table
for the given `user_code`. Ensure a payload record exists first via
`POST /api/v1/payload`.
""",
)
async def create_session(
    body:    CreateSessionRequest,
    service: SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        result = await service.create_session(body)
        return ApiResponse(
            success=True,
            message=(
                f"Session created successfully "
                f"(mode={result.mode}, id={result.session_id})."
            ),
            data=result,
        )
    except Exception as exc:
        _handle_error(exc, "create_session")


# ══════════════════════════════════════════════════════════════════════════════
# POST /session/{session_id}/process
# ══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/{session_id}/process",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Run or re-run AI pipeline on an existing session",
    description="""
Runs (or re-runs) the AI pipeline on an **existing active BACKEND session**.

Use cases
---------
- Session was created without `raw_prompt` — supply it now.
- User wants to re-process with a new prompt or updated file.
- Attach a file to a previously prompt-only session.

**Rules**
- Session must exist and be `active`.
- Session mode must be `BACKEND`.
- If `raw_prompt` is omitted, the stored prompt is reused.
- If `file_base64` + `file_name` are provided, the old file context
  is replaced.
- Session `status` is set to `completed` after successful processing.
""",
)
async def process_session(
    session_id: uuid.UUID,
    body:       ProcessSessionRequest,
    service:    SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        result = await service.process_session(session_id, body)
        return ApiResponse(
            success=True,
            message=(
                f"Session processed successfully "
                f"(provider={result.model_provider}, model={result.model_name})."
            ),
            data=result,
        )
    except Exception as exc:
        _handle_error(exc, f"process_session:{session_id}")


# ══════════════════════════════════════════════════════════════════════════════
# GET /session/{session_id}
# ══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/{session_id}",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Get full session detail by session_id",
    description="""
Fetch the complete session record for a given `session_id`.

- `last_accessed_at` is updated on every successful read.
- Returns `404` if the session does not exist.
- Returns data regardless of `is_active` / `status` —
  expired or closed sessions can still be read.
""",
)
async def get_session(
    session_id: uuid.UUID,
    service:    SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        result = await service.get_session(session_id)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session '{session_id}' not found.",
            )
        return ApiResponse(
            success=True,
            message="Session retrieved successfully.",
            data=result,
        )
    except HTTPException:
        raise
    except Exception as exc:
        _handle_error(exc, f"get_session:{session_id}")


# ══════════════════════════════════════════════════════════════════════════════
# PATCH /session/{session_id}/close
# ══════════════════════════════════════════════════════════════════════════════

@router.patch(
    "/{session_id}/close",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Close / deactivate a session (tab closed)",
    description="""
Marks the session as `completed` and sets `is_active = False`.

Call this when the user closes the browser tab or explicitly ends
the session.  Idempotent — closing an already-closed session is safe.

An optional `reason` string can be stored in `extra_data`.
""",
)
async def close_session(
    session_id: uuid.UUID,
    body:       CloseSessionRequest | None = None,
    service:    SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        result = await service.close_session(session_id, body)
        return ApiResponse(
            success=True,
            message=f"Session '{session_id}' closed successfully.",
            data=result,
        )
    except Exception as exc:
        _handle_error(exc, f"close_session:{session_id}")


# ══════════════════════════════════════════════════════════════════════════════
# DELETE /session/{session_id}
# ══════════════════════════════════════════════════════════════════════════════

@router.delete(
    "/{session_id}",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Hard-delete a session record",
    description="Permanently removes the session row from the database.",
)
async def delete_session(
    session_id: uuid.UUID,
    service:    SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        deleted = await service.delete_session(session_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session '{session_id}' not found.",
            )
        return ApiResponse(
            success=True,
            message=f"Session '{session_id}' deleted.",
            data=None,
        )
    except HTTPException:
        raise
    except Exception as exc:
        _handle_error(exc, f"delete_session:{session_id}")


# ══════════════════════════════════════════════════════════════════════════════
# GET /session/   (paginated list — admin)
# ══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="List all sessions (paginated, admin)",
    description="""
Returns a paginated list of all session records, newest first.

Filters (all optional)
----------------------
- `user_code`   — only sessions for this user
- `mode`        — `BACKEND` or `FRONTEND`
- `status`      — `active` | `completed` | `expired` | `error`
- `active_only` — shortcut: only active sessions
""",
)
async def list_sessions(
    page:        int          = Query(default=1,     ge=1),
    page_size:   int          = Query(default=20,    ge=1, le=100),
    user_code:   str | None   = Query(default=None),
    mode:        str | None   = Query(default=None,  description="BACKEND | FRONTEND"),
    status_filter: str | None = Query(default=None,  alias="status",
                                      description="active | completed | expired | error"),
    active_only: bool         = Query(default=False),
    service:     SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        result = await service.list_sessions(
            page        = page,
            page_size   = page_size,
            user_code   = user_code,
            mode        = mode,
            status      = status_filter,
            active_only = active_only,
        )
        return ApiResponse(
            success=True,
            message=f"Retrieved {len(result.data)} of {result.total} sessions.",
            data=result,
        )
    except Exception as exc:
        _handle_error(exc, "list_sessions")


# ══════════════════════════════════════════════════════════════════════════════
# GET /session/user/{user_code}
# ══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/user/{user_code}",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Get all sessions for a specific user",
    description="""
Returns up to `limit` sessions for the given `user_code`, newest first.
Use `active_only=true` to get only currently open tab sessions.
""",
)
async def get_user_sessions(
    user_code:   str,
    active_only: bool = Query(default=False),
    limit:       int  = Query(default=50, ge=1, le=200),
    service:     SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        sessions = await service.get_sessions_by_user(
            user_code=user_code, active_only=active_only, limit=limit
        )
        return ApiResponse(
            success=True,
            message=f"Found {len(sessions)} session(s) for user '{user_code}'.",
            data=sessions,
        )
    except Exception as exc:
        _handle_error(exc, f"get_user_sessions:{user_code}")


# ══════════════════════════════════════════════════════════════════════════════
# POST /session/admin/expire
# ══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/admin/expire",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Expire all stale sessions (admin)",
    description="""
Scans all `active` sessions whose `expires_at` is in the past and
sets them to `expired` + `is_active=False`.

Call from:
- A scheduler (APScheduler / Celery beat)
- Application startup lifespan hook
- Manually via Swagger for maintenance
""",
)
async def expire_sessions(
    service: SessionService = Depends(get_session_service),
) -> ApiResponse:
    try:
        count = await service.expire_old_sessions()
        return ApiResponse(
            success=True,
            message=f"Expired {count} stale session(s).",
            data={"expired_count": count},
        )
    except Exception as exc:
        _handle_error(exc, "expire_sessions")


# ══════════════════════════════════════════════════════════════════════════════
# GET /session/health
# ══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/health",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Session module health check",
    tags=["Health"],
)
async def session_health() -> ApiResponse:
    return ApiResponse(
        success=True,
        message="Session module is healthy.",
        data={
            "module":    "session",
            "endpoints": [
                "POST   /session/create",
                "POST   /session/{session_id}/process",
                "GET    /session/{session_id}",
                "PATCH  /session/{session_id}/close",
                "DELETE /session/{session_id}",
                "GET    /session/",
                "GET    /session/user/{user_code}",
                "POST   /session/admin/expire",
            ],
        },
    )