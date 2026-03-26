"""
LHSGPT - Optimize: File Parser
Extracts plain text from uploaded context files.
Supports: .txt, .md, .csv, .json, .pdf, .docx
All IO is async-friendly (reads bytes once, parses in-memory).
"""

from __future__ import annotations

import io
import json

from fastapi import UploadFile

from app.core.logger import logger


# ── Public entry point ─────────────────────────────────────────────────────────

async def extract_text_from_file(file: UploadFile) -> str:
    """
    Read the uploaded file and return its textual content.
    Validates size and MIME type before parsing.
    Raises ValueError for unsupported/oversized files.
    """
    from app.core.config import get_settings  # local import avoids circular load
    cfg = get_settings()

    content_type = (file.content_type or "application/octet-stream").lower()

    # ── Extension-based fallback ────────────────────────────────────────────
    # Browsers/clients often send 'application/octet-stream' for any file.
    # Resolve the real type from the filename extension when that happens.
    filename = (file.filename or "").strip()
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    _EXT_MAP: dict[str, str] = {
        "txt":  "text/plain",
        "md":   "text/markdown",
        "csv":  "text/csv",
        "json": "application/json",
        "pdf":  "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "doc":  "application/msword",
    }

    if content_type in ("application/octet-stream", "") and ext in _EXT_MAP:
        content_type = _EXT_MAP[ext]
        logger.debug(
            "content_type resolved from extension | ext={ext} | resolved={ct}",
            ext=ext,
            ct=content_type,
        )

    # ── Size guard ──────────────────────────────────────────────────────────
    raw_bytes = await file.read()
    size = len(raw_bytes)

    if size == 0:
        raise ValueError("Uploaded file is empty.")

    if size > cfg.optimize_max_file_bytes:
        max_mb = cfg.optimize_max_file_bytes / (1024 * 1024)
        raise ValueError(
            f"File is too large ({size / (1024*1024):.1f} MB). "
            f"Maximum allowed: {max_mb:.0f} MB."
        )

    logger.info(
        "Parsing uploaded file | name={name} | type={ct} | size={sz}B",
        name=filename,
        ct=content_type,
        sz=size,
    )

    # ── Dispatch to parser ──────────────────────────────────────────────────
    try:
        if content_type in ("text/plain", "text/markdown", "text/csv"):
            return _parse_text(raw_bytes)

        if content_type == "application/json":
            return _parse_json(raw_bytes)

        if content_type == "application/pdf":
            return _parse_pdf(raw_bytes, filename or "file.pdf")

        if content_type in (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/msword",
        ):
            return _parse_docx(raw_bytes, filename or "file.docx")

        # Fallback: try raw UTF-8 decode for unknown text-like types
        if "text" in content_type:
            return _parse_text(raw_bytes)

        raise ValueError(
            f"Unsupported file type '{content_type}' (extension: .{ext}). "
            f"Allowed extensions: {', '.join(_EXT_MAP.keys())}"
        )

    except ImportError as exc:
        # Re-raise as-is so the route's ImportError handler catches it cleanly
        raise
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Failed to parse file '{filename}': {exc}") from exc


# ── Parsers ───────────────────────────────────────────────────────────────────

def _parse_text(raw: bytes) -> str:
    """Decode plain text / markdown / csv bytes."""
    try:
        return raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return raw.decode("latin-1").strip()


def _parse_json(raw: bytes) -> str:
    """
    Parse JSON and return a human-readable representation.
    Pretty-printed JSON is easier for the LLM to reason about than raw bytes.
    """
    try:
        data = json.loads(raw.decode("utf-8"))
        return json.dumps(data, indent=2, ensure_ascii=False)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON file: {exc}") from exc


def _parse_pdf(raw: bytes, filename: str) -> str:
    """
    Extract text from PDF using pypdf.
    Falls back gracefully if a page has no extractable text.
    """
    try:
        import pypdf  # lazy import — only required when PDFs are uploaded
    except ImportError as exc:
        raise ImportError(
            "pypdf is required for PDF parsing. "
            "Install it: pip install pypdf"
        ) from exc

    reader = pypdf.PdfReader(io.BytesIO(raw))
    pages: list[str] = []
    for i, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        if text.strip():
            pages.append(f"[Page {i + 1}]\n{text.strip()}")

    if not pages:
        raise ValueError(
            f"No extractable text found in '{filename}'. "
            "The PDF may be image-based (scanned). Please upload a text-based PDF."
        )

    return "\n\n".join(pages)


def _parse_docx(raw: bytes, filename: str) -> str:
    """Extract text from .docx using python-docx."""
    try:
        import docx  # lazy import
    except ImportError as exc:
        raise ImportError(
            "python-docx is required for .docx parsing. "
            "Install it: pip install python-docx"
        ) from exc

    doc = docx.Document(io.BytesIO(raw))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]

    if not paragraphs:
        raise ValueError(f"No text content found in '{filename}'.")

    return "\n\n".join(paragraphs)