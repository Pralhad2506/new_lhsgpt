"""
LHSGPT - Utility Helpers
Reusable, stateless functions shared across the application.
"""

from __future__ import annotations

import re
import socket
import time
import uuid
from datetime import datetime, timezone


def utcnow() -> datetime:
    """Return current UTC time (timezone-aware)."""
    return datetime.now(tz=timezone.utc)


def generate_ref_no(prefix: str = "") -> str:
    """
    Generate a unique reference number.
    Format: <prefix><epoch-ms><4-hex>   e.g.  "17738087681606a3f2"
    """
    epoch_ms = int(time.time() * 1000)
    suffix = uuid.uuid4().hex[:4]
    return f"{prefix}{epoch_ms}{suffix}"


def generate_uuid() -> uuid.UUID:
    """Return a new random UUID4."""
    return uuid.uuid4()


def sanitise_string(value: str, max_length: int = 255) -> str:
    """Strip whitespace and truncate to max_length."""
    return value.strip()[:max_length]


def is_valid_ip(ip: str) -> bool:
    """Very lightweight IPv4/IPv6 presence check (not full validation)."""
    ipv4_pattern = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
    return bool(ipv4_pattern.match(ip)) or ":" in ip


def mask_sensitive(value: str, visible_chars: int = 4) -> str:
    """
    Mask a sensitive string for safe logging.
    'mysecretkey' → '****retkey'
    """
    if len(value) <= visible_chars:
        return "*" * len(value)
    return "*" * (len(value) - visible_chars) + value[-visible_chars:]

def get_local_ip() -> str:
    """
    Get local machine IP dynamically.
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))  # Google DNS (no data sent)
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"