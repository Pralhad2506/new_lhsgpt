"""
LHSGPT - Database Base Model
Shared SQLAlchemy declarative base. Every ORM model imports from here.
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """
    All ORM models inherit from this class.
    Provides automatic created_at / updated_at audit columns.
    """

    __abstract__ = True

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def to_dict(self) -> dict:
        """Convert model instance to plain dict (helper for logging/debugging)."""
        return {
            col.name: getattr(self, col.name)
            for col in self.__table__.columns
        }