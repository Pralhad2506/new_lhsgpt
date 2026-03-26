"""
LHSGPT - JSON Response: Pydantic Schemas
Request validation and response serialisation for the json_response feature.

Modes
-----
BACKEND  : Optimizes the raw_prompt via AI provider → returns optimized prompt + AI answer.
FRONTEND : Requires only user_code + mode → returns user_ref_no + IP-based access URL
           that opens the full project dashboard when clicked.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from dotenv import load_dotenv
import os

load_dotenv()  # loads variables from .env

# ── URL constants from .env (never hardcoded) ─────────────────────────────────
DOMAIN_NAME         = os.getenv("DOMAIN_NAME", "")
APP_TYPE_IDENTIFIER = os.getenv("APP_TYPE_IDENTIFIER", "api")
AI_KEYWORD          = os.getenv("AI_KEYWORD", "genai")
APP_PROJECT_NAME    = os.getenv("APP_PROJECT_NAME", "lhsgpt")
APP_PORT            = int(os.getenv("APP_PORT", "8000"))
API_PREFIX          = os.getenv("API_PREFIX", "/api/v1")


def build_canonical_url(endpoint: str) -> str:
    """
    Build a canonical AI URL following the LHS standard.
    Used when DOMAIN_NAME is configured in .env.

    Format:
        https://{DOMAIN}/{APP_TYPE}/{AI_KEYWORD}/{PROJECT}/{ENDPOINT}

    Example:
        https://ai.lighthouseindia.com/api/genai/lhsgpt/prompt-process
    """
    clean_endpoint = endpoint.strip("/").lower().replace(" ", "-")
    return (
        f"https://{DOMAIN_NAME}"
        f"/{APP_TYPE_IDENTIFIER}"
        f"/{AI_KEYWORD}"
        f"/{APP_PROJECT_NAME}"
        f"/{clean_endpoint}"
    )


def build_ip_access_url(ip: str, port: int, api_prefix: str, endpoint: str) -> str:
    """
    Build a fully dynamic IP-based access URL for local/network access.
    This URL opens the full project when clicked (Swagger UI / dashboard).

    Format:
        http://{LOCAL_IP}:{PORT}{API_PREFIX}/{ENDPOINT}

    Example:
        http://192.168.1.105:8000/api/v1/docs
        http://192.168.1.105:8000/api/v1/json-response/process

    Parameters
    ----------
    ip         : str  — local machine IP from get_local_ip()
    port       : int  — APP_PORT from .env
    api_prefix : str  — API_PREFIX from .env  (e.g. /api/v1)
    endpoint   : str  — specific endpoint segment (e.g. docs, json-response/process)
    """
    clean_ep     = endpoint.strip("/").lower()
    clean_prefix = api_prefix.rstrip("/")
    return f"http://{ip}:{port}{clean_prefix}/{clean_ep}"


# ── Request schemas ───────────────────────────────────────────────────────────

class JsonPayloadIdentifier(BaseModel):
    """
    Identifier block — user_ref_no is NEVER accepted from the client.
    It is always fetched from the DB using user_code.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    calling_app_name: str = Field(
        default="LHSGPT",
        max_length=100,
        description="Name of the calling application.",
        examples=["LHSGPT"],
    )
    group_code: str = Field(
        default="LG",
        max_length=20,
        description="Group identifier code.",
        examples=["LG"],
    )
    appkey: str = Field(
        default="LHSGPT",
        max_length=100,
        description="Application key / secret.",
        examples=["LHSGPT"],
    )
    user_code: str = Field(
        ...,
        max_length=50,
        description="Unique identifier for the requesting user. Used to fetch user_ref_no from DB.",
        examples=["RO10"],
    )
    user_timestamp: str = Field(
        ...,
        max_length=30,
        description="Client timestamp in 'YYYY-MM-DD HH:MM:SS' format.",
        examples=["2026-03-18 06:19:12"],
    )
    client_ip: str = Field(
        default="0.0.0.0",
        max_length=45,
        description="IPv4 or IPv6 address of the client.",
        examples=["192.168.100.1"],
    )
    client_hostname: str = Field(
        default="",
        max_length=255,
        description="Hostname of the client machine (optional).",
    )
    client_browser: str = Field(
        default="",
        max_length=200,
        description="Browser and version string (optional).",
        examples=["Chrome-146.0.0.0"],
    )

    @field_validator("user_timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        from datetime import datetime
        try:
            datetime.strptime(v, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            raise ValueError("user_timestamp must be in 'YYYY-MM-DD HH:MM:SS' format.")
        return v


class JsonPayloadData(BaseModel):
    """
    Payload data block.
    `mode` drives all routing logic — normalised to UPPERCASE internally.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    mode: str = Field(
        ...,
        description="Execution mode: 'backend' or 'frontend' (case-insensitive).",
        examples=["backend", "BACKEND", "Backend", "frontend", "FRONTEND", "Frontend"],
    )
    raw_prompt: str | None = Field(
        default=None,
        max_length=32_000,
        description="(BACKEND only) Raw prompt to be optimized and answered by AI.",
    )
    model_provider: str | None = Field(
        default="groq",
        description=(
            "(BACKEND only) Provider alias or model name. "
            "E.g. 'groq', 'openai', 'anthropic', 'gpt-4o', 'claude-3-5-sonnet-20241022'."
        ),
    )
    model_name: str | None = Field(
        default="llama-3.3-70b-versatile",
        description="(BACKEND only) Explicit model name override (optional).",
    )
    file_base64: str | None = Field(
        default=None,
        description="(BACKEND optional) Base64-encoded file content for context.",
    )
    file_name: Optional[str] = Field(
        default=None,
        max_length=255,
        description="(BACKEND optional) Original filename including extension.",
    )

    @field_validator("mode")
    @classmethod
    def normalise_mode(cls, v: str) -> str:
        normalised = v.strip().upper()
        if normalised not in ("BACKEND", "FRONTEND"):
            raise ValueError(
                f"Invalid mode '{v}'. Accepted values: "
                "'backend', 'BACKEND', 'Backend', 'frontend', 'FRONTEND', 'Frontend'."
            )
        return normalised


class JsonRequest(BaseModel):
    """Top-level request body for POST /json-response/process."""

    model_config = ConfigDict(str_strip_whitespace=True)

    payload_identifier: JsonPayloadIdentifier
    payload_data: JsonPayloadData


# ── Response schemas ──────────────────────────────────────────────────────────

class BackendJsonResponse(BaseModel):
    """Returned for BACKEND mode requests."""

    success: bool
    message: str
    user_ref_no: str
    user_code: str
    model_provider: str
    model_name: str
    optimized_prompt: str
    ai_response: str
    input_tokens: int = 0
    output_tokens: int = 0
    has_file_context: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class FrontendJsonResponse(BaseModel):
    """
    Returned for FRONTEND mode requests.

    access_url  : IP-based URL → opens the full project (Swagger / dashboard)
                  when clicked. Dynamically built from local IP + port + prefix.
    canonical_url: LHS standard URL (domain-based, for production use).
    """

    success: bool
    message: str
    user_ref_no: str
    user_code: str
    access_url: str           # http://{LOCAL_IP}:{PORT}/api/v1/docs
    canonical_url: str        # https://ai.lighthouseindia.com/api/genai/lhsgpt/prompt-process
    server_ip: str            # raw IP for reference
    port: int                 # port for reference


class ApiResponse(BaseModel):
    """Uniform JSON envelope used across all json_response endpoints."""

    success: bool
    message: str
    data: Any = None