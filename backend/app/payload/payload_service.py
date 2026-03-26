"""
LHSGPT - Payload Service
Business logic layer. Routes know nothing about DB internals;
the service knows nothing about HTTP. Clean separation of concerns.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logger import logger
from app.payload.payload_models import Payload
from app.payload.payload_schemas import (
    CreatePayloadRequest,
    PaginatedPayloadResponse,
    PayloadResponse,
)


class PayloadService:
    """
    All database operations related to Payload live here.
    Accepts an AsyncSession injected by the route (dependency inversion).
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ── Helpers ────────────────────────────────────────────────────────────

    @staticmethod
    def _generate_user_ref_no() -> str:
        """
        Auto-generate a unique user_ref_no.
        Format: <epoch-ms><4-hex-chars>  →  e.g. "17738087681606a3f2"
        Epoch milliseconds ensure time-ordering; the hex suffix avoids
        collisions for simultaneous requests.
        """
        epoch_ms = int(time.time() * 1000)
        suffix = uuid.uuid4().hex[:4]
        return f"{epoch_ms}{suffix}"

    # ── Create ─────────────────────────────────────────────────────────────

    async def create_payload(
        self, request: CreatePayloadRequest
    ) -> PayloadResponse:
        """
        Persist a new payload record.
        Generates user_ref_no automatically; ignores any client-supplied value.
        """
        identifier = request.payload_identifier

        user_ref_no = self._generate_user_ref_no()

        logger.info(
            "Creating payload | user_ref_no={ref} | user_code={code} | ip={ip}",
            ref=user_ref_no,
            code=identifier.user_code,
            ip=identifier.client_ip,
        )

        payload = Payload(
            user_ref_no=user_ref_no,
            calling_app_name=identifier.calling_app_name,
            group_code=identifier.group_code,
            appkey=identifier.appkey,
            user_code=identifier.user_code,
            user_timestamp=identifier.user_timestamp,
            client_ip=identifier.client_ip,
            client_hostname=identifier.client_hostname,
            client_browser=identifier.client_browser,
            payload_data=request.payload_data,
        )

        self._db.add(payload)
        await self._db.flush()        # get DB-generated values without commit
        await self._db.refresh(payload)

        logger.info(
            "Payload created successfully | id={id} | user_ref_no={ref}",
            id=payload.id,
            ref=payload.user_ref_no,
        )
        return PayloadResponse.from_orm_model(payload)

    # ── Read (single) ──────────────────────────────────────────────────────

    async def get_payload_by_id(self, payload_id: uuid.UUID) -> PayloadResponse | None:
        """Fetch a single payload record by its primary key."""
        logger.debug("Fetching payload | id={id}", id=payload_id)

        result = await self._db.execute(
            select(Payload).where(Payload.id == payload_id)
        )
        payload = result.scalar_one_or_none()

        if payload is None:
            logger.warning("Payload not found | id={id}", id=payload_id)
            return None

        return PayloadResponse.from_orm_model(payload)

    # ── Read (list / paginated) ────────────────────────────────────────────

    async def get_all_payloads(
        self,
        page: int = 1,
        page_size: int = 20,
        user_code: str | None = None,
    ) -> PaginatedPayloadResponse:
        """
        Return a paginated list of payloads.
        Optional server-side filter by user_code.
        """
        logger.info(
            "Listing payloads | page={page} | page_size={size} | filter_user_code={uc}",
            page=page,
            size=page_size,
            uc=user_code,
        )

        query = select(Payload).order_by(Payload.created_at.desc())

        if user_code:
            query = query.where(Payload.user_code == user_code)

        # Total count (same filter, no pagination)
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self._db.execute(count_query)
        total = total_result.scalar_one()

        # Apply pagination
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        result = await self._db.execute(query)
        payloads = result.scalars().all()

        return PaginatedPayloadResponse(
            total=total,
            page=page,
            page_size=page_size,
            data=[PayloadResponse.from_orm_model(p) for p in payloads],
        )