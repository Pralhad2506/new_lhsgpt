"""
LHSGPT - Logging Configuration
Uses loguru for structured, leveled, file+console logging.
One setup_logging() call wires everything; all modules just do:
    from app.core.logger import logger
"""

import sys
from pathlib import Path

from loguru import logger

from app.core.config import get_settings


def setup_logging() -> None:
    """
    Configure loguru handlers:
      - Console  : coloured, human-readable
      - File     : JSON-structured, rotating 10 MB, 7-day retention
    Called once at application startup.
    """
    settings = get_settings()

    # Ensure log directory exists
    log_path = Path(settings.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    # Remove default handler
    logger.remove()

    # ── Console handler ────────────────────────────────────────────────
    logger.add(
        sys.stdout,
        level=settings.log_level,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
            "<level>{message}</level>"
        ),
        colorize=True,
        backtrace=True,
        diagnose=settings.debug,
    )

    # ── File handler (JSON) ────────────────────────────────────────────
    logger.add(
        settings.log_file,
        level=settings.log_level,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {name}:{function}:{line} | {message}",
        rotation="10 MB",
        retention="7 days",
        compression="zip",
        backtrace=True,
        diagnose=settings.debug,
        enqueue=True,        # thread-safe async writes
    )

    logger.info(
        "Logging initialised | env={env} | level={level} | file={file}",
        env=settings.app_env,
        level=settings.log_level,
        file=settings.log_file,
    )


# Re-export so callers only need one import
__all__ = ["logger", "setup_logging"]