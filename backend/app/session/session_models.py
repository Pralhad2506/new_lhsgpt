"""
LHSGPT - Session Management: ORM Model
═══════════════════════════════════════════════════════════════════════
Maps to the `user_sessions` table in PostgreSQL.

One session  = one browser tab.
One tab      = one session_id (UUID).

A session stores:
  - Who owns it           (user_code, user_ref_no)
  - What was processed    (raw_prompt, optimized_prompt, ai_response,
                           file metadata, model info)
  - Current state         (status, mode, is_active)
  - Lifecycle timestamps  (created_at, updated_at, expires_at,
                           last_accessed_at)

No file bytes are persisted — only extracted text (file_context_text)
and the original filename (file_name).
═══════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class UserSession(Base):
    """
    Persists one browser-tab session per row.

    Lifecycle
    ---------
    CREATE  → status='active',    is_active=True
    READ    → last_accessed_at updated
    COMPLETE→ status='completed', is_active=False
    EXPIRE  → status='expired',   is_active=False  (via cleanup job)
    ERROR   → status='error',     error_message populated
    """

    __tablename__ = "user_sessions"

    # ── Primary key ──────────────────────────────────────────────────────────
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
        comment="Session ID — one per browser tab",
    )

    # ── Owner ────────────────────────────────────────────────────────────────
    user_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        comment="User code from payload_identifier",
    )
    user_ref_no: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        comment="Resolved user_ref_no from payloads table",
    )

    # ── Mode & state ─────────────────────────────────────────────────────────
    mode: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        comment="'BACKEND' or 'FRONTEND'",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
        server_default="active",
        comment="'active' | 'completed' | 'expired' | 'error'",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
        index=True,
        comment="Quick flag — False once session is closed/expired",
    )

    # ── Prompt / AI data (BACKEND) ───────────────────────────────────────────
    raw_prompt: Mapped[str | None] = mapped_column(
        Text, nullable=True,
        comment="Original prompt submitted by the user",
    )
    optimized_prompt: Mapped[str | None] = mapped_column(
        Text, nullable=True,
        comment="Prompt after AI optimization",
    )
    ai_response: Mapped[str | None] = mapped_column(
        Text, nullable=True,
        comment="Final AI-generated answer",
    )
    model_provider: Mapped[str | None] = mapped_column(
        String(50), nullable=True,
        comment="'groq' | 'openai' | 'anthropic'",
    )
    model_name: Mapped[str | None] = mapped_column(
        String(100), nullable=True,
        comment="Exact model identifier string",
    )
    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0",
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0",
    )
    has_file_context: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false",
    )

    # ── File metadata (NO raw bytes stored) ──────────────────────────────────
    file_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True,
        comment="Original uploaded filename",
    )
    file_context_text: Mapped[str | None] = mapped_column(
        Text, nullable=True,
        comment="Extracted plain-text content of the uploaded file",
    )

    # ── Frontend data ────────────────────────────────────────────────────────
    canonical_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True,
        comment="Generated canonical AI URL (FRONTEND mode only)",
    )

    # ── Client info (carried from payload_identifier) ─────────────────────────
    calling_app_name: Mapped[str] = mapped_column(
        String(100), nullable=False, default="LHSGPT",
    )
    group_code: Mapped[str] = mapped_column(
        String(20), nullable=False, default="LG",
    )
    appkey: Mapped[str] = mapped_column(
        String(100), nullable=False, default="LHSGPT",
    )
    user_timestamp: Mapped[str] = mapped_column(
        String(30), nullable=False,
    )
    client_ip: Mapped[str] = mapped_column(
        String(45), nullable=False, default="0.0.0.0",
    )
    client_hostname: Mapped[str] = mapped_column(
        String(255), nullable=True, default="",
    )
    client_browser: Mapped[str] = mapped_column(
        String(200), nullable=True, default="",
    )

    # ── Extensibility & diagnostics ───────────────────────────────────────────
    extra_data: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True, default=dict,
        comment="JSONB bag — add any future keys here without schema migration",
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True,
        comment="Populated when status == 'error'",
    )

    # ── Lifecycle timestamps ──────────────────────────────────────────────────
    # created_at / updated_at come from Base automatically
    last_accessed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Touched on every read — used to detect idle sessions",
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True,
        comment="Hard expiry (default: SESSION_TTL_HOURS after creation)",
    )

    # ── Repr & helpers ────────────────────────────────────────────────────────

    def __repr__(self) -> str:
        return (
            f"<UserSession id={self.id} "
            f"user_code={self.user_code} "
            f"mode={self.mode} "
            f"status={self.status}>"
        )

    def to_dict(self) -> dict:
        """Full dict — useful for logging / debugging."""
        return {col.name: getattr(self, col.name) for col in self.__table__.columns}


# ── Constant namespaces (import instead of magic strings) ─────────────────────

class SessionStatus:
    ACTIVE    = "active"
    COMPLETED = "completed"
    EXPIRED   = "expired"
    ERROR     = "error"
    ALL       = ("active", "completed", "expired", "error")


class SessionMode:
    BACKEND  = "BACKEND"
    FRONTEND = "FRONTEND"
    ALL      = ("BACKEND", "FRONTEND")