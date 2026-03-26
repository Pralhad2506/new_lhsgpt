"""
LHSGPT - Payload Pydantic Schemas
Request validation and response serialisation.
All field constraints are declared here — no magic numbers elsewhere.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ── Request schemas ──────────────────────────────────────────────────────────

class PayloadIdentifierRequest(BaseModel):
    """
    Identifier block sent by the client.
    `user_ref_no` is auto-generated server-side; clients may omit it.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    calling_app_name: str = Field(
        ...,
        max_length=100,
        description="Name of the application making the request",
        examples=["LHSGPT"],
    )
    group_code: str = Field(
        ...,
        max_length=20,
        description="Group identifier code",
        examples=["LI"],
    )
    appkey: str = Field(
        ...,
        max_length=100,
        description="Application key / secret",
        examples=["LHSGPT"],
    )
    user_code: str = Field(
        ...,
        max_length=50,
        description="Unique identifier for the requesting user",
        examples=["RO10"],
    )
    user_timestamp: str = Field(
        ...,
        max_length=30,
        description="Client timestamp in 'YYYY-MM-DD HH:MM:SS' format",
        examples=["2026-03-18 06:19:12"],
    )
    client_ip: str = Field(
        ...,
        max_length=45,
        description="IPv4 or IPv6 address of the client",
        examples=["192.168.100.1"],
    )
    client_hostname: str = Field(
        default="",
        max_length=255,
        description="Hostname of the client machine (optional)",
    )
    client_browser: str = Field(
        default="",
        max_length=200,
        description="Browser and version string",
        examples=["Chrome-146.0.0.0"],
    )

    @field_validator("user_timestamp")
    @classmethod
    def validate_timestamp_format(cls, v: str) -> str:
        try:
            datetime.strptime(v, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            raise ValueError("user_timestamp must be in 'YYYY-MM-DD HH:MM:SS' format")
        return v


class CreatePayloadRequest(BaseModel):
    """Top-level request body for POST /payload."""

    model_config = ConfigDict(str_strip_whitespace=True)

    payload_identifier: PayloadIdentifierRequest
    payload_data: dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary application-specific payload",
    )


# ── Response schemas ─────────────────────────────────────────────────────────

class PayloadIdentifierResponse(BaseModel):
    """Serialised identifier block returned in responses."""

    model_config = ConfigDict(from_attributes=True)

    user_ref_no: str
    calling_app_name: str
    group_code: str
    appkey: str
    user_code: str
    user_timestamp: str
    client_ip: str
    client_hostname: str
    client_browser: str


class PayloadResponse(BaseModel):
    """Full payload record returned in GET / POST responses."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    payload_identifier: PayloadIdentifierResponse
    payload_data: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_model(cls, obj: Any) -> "PayloadResponse":
        """
        Factory method: builds response from ORM Payload instance.
        Keeps the nested `payload_identifier` shape without duplication.
        """
        identifier = PayloadIdentifierResponse(
            user_ref_no=obj.user_ref_no,
            calling_app_name=obj.calling_app_name,
            group_code=obj.group_code,
            appkey=obj.appkey,
            user_code=obj.user_code,
            user_timestamp=obj.user_timestamp,
            client_ip=obj.client_ip,
            client_hostname=obj.client_hostname or "",
            client_browser=obj.client_browser or "",
        )
        return cls(
            id=obj.id,
            payload_identifier=identifier,
            payload_data=obj.payload_data or {},
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )


class PaginatedPayloadResponse(BaseModel):
    """Wrapper for the list-all endpoint with basic pagination metadata."""

    total: int = Field(..., description="Total records in the database")
    page: int = Field(..., description="Current page (1-based)")
    page_size: int = Field(..., description="Number of records per page")
    data: list[PayloadResponse]


class ApiResponse(BaseModel):
    """Generic envelope for all API responses."""

    success: bool
    message: str
    data: Any = None