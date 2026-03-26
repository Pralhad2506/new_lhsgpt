"""
LHSGPT - Payload Routes
HTTP layer only. No business logic; delegates everything to PayloadService.
Each endpoint is fully documented for auto-generated OpenAPI / Swagger UI.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logger import logger
from app.database.session import get_db
from app.payload.payload_schemas import (
    ApiResponse,
    CreatePayloadRequest,
    PaginatedPayloadResponse,
    PayloadResponse,
)
from app.payload.payload_service import PayloadService

router = APIRouter(prefix="/payload", tags=["Payload"])


# ── Dependency ────────────────────────────────────────────────────────────────

def get_payload_service(db: AsyncSession = Depends(get_db)) -> PayloadService:
    """Inject PayloadService with an active DB session."""
    return PayloadService(db)


# ── POST /payload  ────────────────────────────────────────────────────────────

@router.post(
    "/",
    response_model=ApiResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a new payload",
    description=(
        "Accepts a `payload_identifier` block and an optional `payload_data` dict. "
        "`user_ref_no` is auto-generated server-side; any client-supplied value is ignored. "
        "The full record (including the generated `user_ref_no`) is returned on success."
    ),
)
async def create_payload(
    body: CreatePayloadRequest,
    service: PayloadService = Depends(get_payload_service),
) -> ApiResponse:
    """Create and persist a new payload record."""
    try:
        result = await service.create_payload(body)
        return ApiResponse(
            success=True,
            message="Payload created successfully.",
            data=result,
        )
    except Exception as exc:
        logger.exception("Unexpected error while creating payload: {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred. Please try again later.",
        ) from exc


# ── GET /payload  ─────────────────────────────────────────────────────────────

@router.get(
    "/",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="List all payloads (paginated)",
    description=(
        "Returns a paginated list of all payload records ordered by creation time (newest first). "
        "Optionally filter by `user_code`."
    ),
)
async def list_payloads(
    page: int = Query(default=1, ge=1, description="Page number (1-based)"),
    page_size: int = Query(default=20, ge=1, le=100, description="Records per page (max 100)"),
    user_code: str | None = Query(default=None, description="Filter by user_code"),
    service: PayloadService = Depends(get_payload_service),
) -> ApiResponse:
    """Retrieve a paginated list of payload records."""
    try:
        result = await service.get_all_payloads(
            page=page, page_size=page_size, user_code=user_code
        )
        return ApiResponse(
            success=True,
            message=f"Retrieved {len(result.data)} of {result.total} records.",
            data=result,
        )
    except Exception as exc:
        logger.exception("Unexpected error while listing payloads: {err}", err=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred. Please try again later.",
        ) from exc


# ── GET /payload/{id}  ────────────────────────────────────────────────────────

@router.get(
    "/{payload_id}",
    response_model=ApiResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a single payload by ID",
)
async def get_payload(
    payload_id: uuid.UUID,
    service: PayloadService = Depends(get_payload_service),
) -> ApiResponse:
    """Fetch one payload record by its UUID primary key."""
    result = await service.get_payload_by_id(payload_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payload with id '{payload_id}' not found.",
        )
    return ApiResponse(
        success=True,
        message="Payload retrieved successfully.",
        data=result,
    )