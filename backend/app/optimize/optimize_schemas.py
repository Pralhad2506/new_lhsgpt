"""
LHSGPT - Optimize: Schemas
Request validation and response serialisation for the optimize feature.
All constraints are declared here; nothing is hardcoded in routes or service.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import get_settings

settings = get_settings()


# ── Response schemas ─────────────────────────────────────────────────────────

class OptimizeResponse(BaseModel):
    """Returned on a successful prompt optimization."""
    model_config = ConfigDict(populate_by_name=True, protected_namespaces=())
    optimized_prompt: str = Field(
        ...,
        description="The fully optimized, production-ready prompt.",
    )
    model_used: str = Field(
        ...,
        description="Exact model identifier reported by the provider.",
    )
    provider: str = Field(
        ...,
        description="Which AI provider handled this request (groq / openai / anthropic).",
    )
    has_file_context: bool = Field(
        ...,
        description="True when a context file was parsed and injected.",
    )
    input_tokens: int = Field(default=0, description="Tokens consumed in the prompt.")
    output_tokens: int = Field(default=0, description="Tokens generated in the response.")
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Provider-specific metadata (finish_reason, request_id, …).",
    )


class ApiResponse(BaseModel):
    """Uniform JSON envelope used across all LHSGPT endpoints."""

    success: bool
    message: str
    data: Any = None


class SupportedModelsResponse(BaseModel):
    """Structure returned by GET /optimize/models."""
    providers: dict[str, dict]