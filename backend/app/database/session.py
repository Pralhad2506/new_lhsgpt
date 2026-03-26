"""
LHSGPT - Async Database Session
Provides:
  - async_engine       : SQLAlchemy async engine (singleton)
  - AsyncSessionLocal  : session factory
  - get_db()           : FastAPI dependency that yields a session per request
  - init_db()          : creates all tables on startup (dev / first-run)
"""

from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.core.logger import logger
from app.database.base import Base

settings = get_settings()

# ── Engine ─────────────────────────────────────────────────────────────────
async_engine = create_async_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_pre_ping=True,      # drop stale connections automatically
    echo=settings.debug,     # SQL logging only in debug mode
    future=True,
)

# ── Session factory ─────────────────────────────────────────────────────────
AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


# ── FastAPI dependency ──────────────────────────────────────────────────────
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Yields one AsyncSession per HTTP request.
    Session is always closed — even on exception.
    Usage:
        async def my_endpoint(db: AsyncSession = Depends(get_db)): ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Table initialisation (startup) ──────────────────────────────────────────
async def init_db() -> None:
    """
    Create all tables that don't exist yet.
    In production prefer Alembic migrations; this is a safe fallback.
    """
    logger.info("Initialising database tables...")
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables ready.")