"""
LHSGPT - Payload ORM Model
Maps to the `payloads` table in PostgreSQL.
All columns are driven by the API contract — nothing hardcoded.
"""

import uuid

from sqlalchemy import JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Payload(Base):
    """
    Stores every inbound payload request.

    Columns
    -------
    id               : internal PK (UUID)
    user_ref_no      : auto-generated unique reference for this request
    calling_app_name : name of the calling application
    group_code       : group identifier
    appkey           : application key
    user_code        : unique user code
    user_timestamp   : timestamp provided by the client
    client_ip        : client IP address
    client_hostname  : client hostname (may be blank)
    client_browser   : browser/version string
    payload_data     : arbitrary JSON payload body
    created_at       : row creation time  (from Base)
    updated_at       : last update time   (from Base)
    """

    __tablename__ = "payloads"

    # ── Primary key ─────────────────────────────────────────────────────
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )

    # ── payload_identifier fields ────────────────────────────────────────
    user_ref_no: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        index=True,
        comment="Auto-generated unique reference number",
    )
    calling_app_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    group_code: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    appkey: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    user_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        comment="Unique identifier for the requesting user",
    )
    user_timestamp: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        comment="Client-provided timestamp string",
    )
    client_ip: Mapped[str] = mapped_column(
        String(45),    # supports IPv6
        nullable=False,
    )
    client_hostname: Mapped[str] = mapped_column(
        String(255),
        nullable=True,
        default="",
    )
    client_browser: Mapped[str] = mapped_column(
        String(200),
        nullable=True,
        default="",
    )

    # ── Flexible payload body ────────────────────────────────────────────
    payload_data: Mapped[dict] = mapped_column(
        JSON,
        nullable=True,
        default=dict,
        comment="Arbitrary JSON payload body",
    )

    def __repr__(self) -> str:
        return (
            f"<Payload id={self.id} "
            f"user_ref_no={self.user_ref_no} "
            f"user_code={self.user_code}>"
        )