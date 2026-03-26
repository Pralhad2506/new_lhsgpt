"""
LHSGPT - Session Management: Pydantic Schemas
═══════════════════════════════════════════════════════════════════════
All request validation and response serialisation for the session
feature lives here.  No magic numbers or strings in routes/service.

Schema map
----------
Requests
  CreateSessionRequest      POST /session/create
  ProcessSessionRequest     POST /session/{session_id}/process
  CloseSessionRequest       PATCH /session/{session_id}/close

Responses
  SessionIdentifierInfo     nested identifier block in responses
  SessionResponse           single session record (full detail)
  SessionSummaryResponse    lightweight record for list endpoints
  PaginatedSessionResponse  paginated list wrapper
  ApiResponse               uniform envelope for ALL endpoints
═══════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ── Request schemas ───────────────────────────────────────────────────────────

class SessionIdentifierRequest(BaseModel):
    """
    Identifier block — same shape as JsonPayloadIdentifier / PayloadIdentifierRequest.
    user_ref_no is NEVER accepted from the client; it is always resolved
    from the database using user_code.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    calling_app_name: str = Field(
        default="LHSGPT", max_length=100,
        examples=["LHSGPT"],
    )
    group_code: str = Field(
        default="LG", max_length=20,
        examples=["LG"],
    )
    appkey: str = Field(
        default="LHSGPT", max_length=100,
        examples=["LHSGPT"],
    )
    user_code: str = Field(
        ..., max_length=50,
        description="Unique user identifier. Used to fetch user_ref_no from DB.",
        examples=["RO10"],
    )
    user_timestamp: str = Field(
        ..., max_length=30,
        description="Client timestamp in 'YYYY-MM-DD HH:MM:SS' format.",
        examples=["2026-03-18 06:19:12"],
    )
    client_ip: str = Field(
        default="0.0.0.0", max_length=45,
        examples=["192.168.100.1"],
    )
    client_hostname: str = Field(default="", max_length=255)
    client_browser: str  = Field(default="", max_length=200, examples=["Chrome-146.0.0.0"])

    @field_validator("user_timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        from datetime import datetime as dt
        try:
            dt.strptime(v, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            raise ValueError("user_timestamp must be in 'YYYY-MM-DD HH:MM:SS' format.")
        return v


class SessionPayloadData(BaseModel):
    """
    Data block for session creation.
    mode is normalised to UPPERCASE.
    All AI fields are optional here — they can be supplied at
    POST /session/{session_id}/process instead.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    mode: str = Field(
        ...,
        description="'backend' or 'frontend' (case-insensitive).",
        examples=["backend", "BACKEND", "Backend", "frontend", "FRONTEND", "Frontend"],
    )
    # BACKEND optional at creation — can be supplied at /process
    raw_prompt:     str | None = Field(default=None, max_length=32_000)
    model_provider: str | None = Field(default=None)
    model_name:     str | None = Field(default=None)
    file_base64:    str | None = Field(default=None, description="Base64-encoded file bytes.")
    file_name:      str | None = Field(default=None, max_length=255)

    @field_validator("mode")
    @classmethod
    def normalise_mode(cls, v: str) -> str:
        upper = v.strip().upper()
        if upper not in ("BACKEND", "FRONTEND"):
            raise ValueError(
                f"Invalid mode '{v}'. "
                "Accepted: 'backend', 'BACKEND', 'Backend', "
                "'frontend', 'FRONTEND', 'Frontend'."
            )
        return upper


class CreateSessionRequest(BaseModel):
    """
    Top-level body for POST /session/create.
    Creates a new session tied to one browser tab.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    payload_identifier: SessionIdentifierRequest
    payload_data:       SessionPayloadData


class ProcessSessionRequest(BaseModel):
    """
    Body for POST /session/{session_id}/process.
    Allows updating AI fields on an existing ACTIVE session.
    All fields optional — only supplied ones are updated.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    raw_prompt:     str | None = Field(default=None, max_length=32_000)
    model_provider: str | None = Field(default=None)
    model_name:     str | None = Field(default=None)
    file_base64:    str | None = Field(default=None)
    file_name:      str | None = Field(default=None, max_length=255)


class CloseSessionRequest(BaseModel):
    """
    Body for PATCH /session/{session_id}/close.
    Marks the session as completed and deactivates it.
    """

    reason: str | None = Field(
        default=None, max_length=255,
        description="Optional reason for closing the session.",
    )


# ── Response schemas ──────────────────────────────────────────────────────────

class SessionIdentifierInfo(BaseModel):
    """Nested identifier block surfaced in session responses."""

    model_config = ConfigDict(from_attributes=True)

    user_ref_no:      str
    user_code:        str
    calling_app_name: str
    group_code:       str
    appkey:           str
    user_timestamp:   str
    client_ip:        str
    client_hostname:  str
    client_browser:   str


class SessionResponse(BaseModel):
    """
    Full session record.
    Returned by: create, get-by-id, process, close.
    """

    model_config = ConfigDict(from_attributes=True)

    session_id:         uuid.UUID
    mode:               str
    status:             str
    is_active:          bool

    payload_identifier: SessionIdentifierInfo

    # AI result (BACKEND)
    raw_prompt:         str | None = None
    optimized_prompt:   str | None = None
    ai_response:        str | None = None
    model_provider:     str | None = None
    model_name:         str | None = None
    input_tokens:       int = 0
    output_tokens:      int = 0
    has_file_context:   bool = False
    file_name:          str | None = None

    # Frontend result
    canonical_url:      str | None = None

    # Timestamps
    created_at:         datetime
    updated_at:         datetime
    last_accessed_at:   datetime | None = None
    expires_at:         datetime | None = None

    # Extra
    extra_data:         dict[str, Any] = Field(default_factory=dict)
    error_message:      str | None = None

    @classmethod
    def from_orm(cls, obj: Any) -> "SessionResponse":
        """
        Factory — builds SessionResponse from a UserSession ORM instance.
        Constructs the nested payload_identifier block.
        """
        identifier = SessionIdentifierInfo(
            user_ref_no      = obj.user_ref_no,
            user_code        = obj.user_code,
            calling_app_name = obj.calling_app_name,
            group_code       = obj.group_code,
            appkey           = obj.appkey,
            user_timestamp   = obj.user_timestamp,
            client_ip        = obj.client_ip,
            client_hostname  = obj.client_hostname or "",
            client_browser   = obj.client_browser  or "",
        )
        return cls(
            session_id        = obj.id,
            mode              = obj.mode,
            status            = obj.status,
            is_active         = obj.is_active,
            payload_identifier= identifier,
            raw_prompt        = obj.raw_prompt,
            optimized_prompt  = obj.optimized_prompt,
            ai_response       = obj.ai_response,
            model_provider    = obj.model_provider,
            model_name        = obj.model_name,
            input_tokens      = obj.input_tokens,
            output_tokens     = obj.output_tokens,
            has_file_context  = obj.has_file_context,
            file_name         = obj.file_name,
            canonical_url     = obj.canonical_url,
            created_at        = obj.created_at,
            updated_at        = obj.updated_at,
            last_accessed_at  = obj.last_accessed_at,
            expires_at        = obj.expires_at,
            extra_data        = obj.extra_data or {},
            error_message     = obj.error_message,
        )


class SessionSummaryResponse(BaseModel):
    """
    Lightweight record for list / paginated endpoints.
    Does NOT include prompt text or AI response to keep payloads small.
    """

    model_config = ConfigDict(from_attributes=True)

    session_id:     uuid.UUID
    user_code:      str
    user_ref_no:    str
    mode:           str
    status:         str
    is_active:      bool
    model_provider: str | None = None
    model_name:     str | None = None
    has_file_context: bool = False
    created_at:     datetime
    updated_at:     datetime
    expires_at:     datetime | None = None

    @classmethod
    def from_orm(cls, obj: Any) -> "SessionSummaryResponse":
        return cls(
            session_id      = obj.id,
            user_code       = obj.user_code,
            user_ref_no     = obj.user_ref_no,
            mode            = obj.mode,
            status          = obj.status,
            is_active       = obj.is_active,
            model_provider  = obj.model_provider,
            model_name      = obj.model_name,
            has_file_context= obj.has_file_context,
            created_at      = obj.created_at,
            updated_at      = obj.updated_at,
            expires_at      = obj.expires_at,
        )


class PaginatedSessionResponse(BaseModel):
    """Wrapper for paginated session list endpoints."""

    total:     int  = Field(..., description="Total matching records")
    page:      int  = Field(..., description="Current page (1-based)")
    page_size: int  = Field(..., description="Records per page")
    data:      list[SessionSummaryResponse]


# ── Uniform API envelope ──────────────────────────────────────────────────────

class ApiResponse(BaseModel):
    """Generic envelope for all session endpoints — mirrors other modules."""

    success: bool
    message: str
    data:    Any = None