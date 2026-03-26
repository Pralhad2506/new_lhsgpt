"""
LHSGPT - JSON Response: Service
Orchestrates BACKEND and FRONTEND mode processing.

BACKEND  → fetch user_ref_no from DB → parse file (if any) →
           optimize prompt → call AI for final answer → return result.

FRONTEND → fetch user_ref_no from DB →
           get local machine IP (via helpers.get_local_ip()) →
           build IP-based access URL (opens full project when clicked) →
           build canonical LHS URL →
           return both URLs + server_ip + port.

No data is stored in the database by this service.
user_ref_no is ONLY READ from the existing payloads table.
"""

from __future__ import annotations

import base64
from typing import Any

from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logger import logger
from app.optimize.base_provider import OptimizeResult
from app.optimize.providers import get_provider
from app.payload.payload_models import Payload
from app.utils.helpers import get_local_ip          # ← reuse existing helper
from app.json_response.json_schemas import (
    APP_PORT,
    API_PREFIX,
    BackendJsonResponse,
    FrontendJsonResponse,
    JsonRequest,
    build_canonical_url,
    build_ip_access_url,
)

settings = get_settings()

# ── Canonical endpoint segment for this feature ───────────────────────────────
_ENDPOINT_SEGMENT = "prompt-process"

# ── Swagger UI endpoint — clicking access_url opens the full project ──────────
_SWAGGER_ENDPOINT = "dashboard"


class JsonResponseService:
    """
    Stateless-ish service — requires AsyncSession for DB reads only.
    No writes performed; all AI results are returned directly.
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ─────────────────────────────────────────────────────────────────────────
    # Public entry point
    # ─────────────────────────────────────────────────────────────────────────

    async def process(
        self, request: JsonRequest
    ) -> BackendJsonResponse | FrontendJsonResponse:
        """
        Route to BACKEND or FRONTEND handler based on normalised mode.
        """
        mode      = request.payload_data.mode   # already UPPERCASE from schema
        user_code = request.payload_identifier.user_code

        logger.info(
            "JsonResponseService.process | mode={mode} | user_code={uc}",
            mode=mode,
            uc=user_code,
        )

        # Fetch user_ref_no from DB for this user_code (read-only)
        user_ref_no = await self._fetch_user_ref_no(user_code)

        if mode == "BACKEND":
            return await self._handle_backend(request, user_ref_no)
        else:
            return await self._handle_frontend(request, user_ref_no)

    # ─────────────────────────────────────────────────────────────────────────
    # BACKEND handler
    # ─────────────────────────────────────────────────────────────────────────

    async def _handle_backend(
        self,
        request: JsonRequest,
        user_ref_no: str,
    ) -> BackendJsonResponse:
        """
        BACKEND mode:
        1. Validate raw_prompt is present.
        2. Resolve model/provider.
        3. Parse file context (if base64 file provided).
        4. Optimize the prompt via existing OptimizeService logic.
        5. Call AI again with the OPTIMIZED prompt for a high-quality answer.
        6. Return structured result.
        """
        pd        = request.payload_data
        user_code = request.payload_identifier.user_code

        # ── 1. Validate ──────────────────────────────────────────────────────
        if not pd.raw_prompt or not pd.raw_prompt.strip():
            raise ValueError("'raw_prompt' is required for BACKEND mode.")
        if not pd.model_provider:
            raise ValueError("'model_provider' is required for BACKEND mode.")

        raw_prompt = pd.raw_prompt.strip()

        # ── 2. Resolve model / provider ──────────────────────────────────────
        model_key     = (
            pd.model_name if pd.model_name and pd.model_name.strip()
            else pd.model_provider
        )
        provider      = get_provider(model_key)
        resolved_model = self._resolve_model(model_key, provider.provider_name)

        logger.info(
            "Backend | provider={p} | model={m} | user_code={uc}",
            p=provider.provider_name,
            m=resolved_model,
            uc=user_code,
        )

        # ── 3. Parse file context ────────────────────────────────────────────
        file_context: str | None = None
        if pd.file_base64 and pd.file_name:
            file_context = await self._parse_base64_file(
                pd.file_base64, pd.file_name
            )
            logger.info(
                "File context parsed | file={name} | chars={n}",
                name=pd.file_name,
                n=len(file_context),
            )

        # ── 4. Optimize the prompt ───────────────────────────────────────────
        optimize_result: OptimizeResult = await provider.optimize(
            prompt=raw_prompt,
            model=resolved_model,
            file_context=file_context,
        )
        optimized_prompt = optimize_result.optimized_prompt

        logger.info(
            "Prompt optimized | in={inp} | out={out}",
            inp=optimize_result.input_tokens,
            out=optimize_result.output_tokens,
        )

        # ── 5. Generate AI answer using the optimized prompt ─────────────────
        ai_response, answer_tokens = await self._generate_ai_answer(
            optimized_prompt=optimized_prompt,
            file_context=file_context,
            provider=provider,
            model=resolved_model,
        )

        total_input  = optimize_result.input_tokens  + answer_tokens.get("input", 0)
        total_output = optimize_result.output_tokens + answer_tokens.get("output", 0)

        logger.info(
            "AI answer generated | provider={p} | total_in={i} | total_out={o}",
            p=provider.provider_name,
            i=total_input,
            o=total_output,
        )

        return BackendJsonResponse(
            success=True,
            message="Prompt optimized and AI response generated successfully.",
            user_ref_no=user_ref_no,
            user_code=user_code,
            model_provider=provider.provider_name,
            model_name=optimize_result.model_used,
            optimized_prompt=optimized_prompt,
            ai_response=ai_response,
            input_tokens=total_input,
            output_tokens=total_output,
            has_file_context=file_context is not None,
            metadata=optimize_result.metadata,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # FRONTEND handler
    # ─────────────────────────────────────────────────────────────────────────

    async def _handle_frontend(
        self,
        request: JsonRequest,
        user_ref_no: str,
    ) -> FrontendJsonResponse:
        """
        FRONTEND mode:
        1. user_code + mode are the only required fields.
        2. Get local machine IP dynamically via get_local_ip() helper.
        3. Build IP-based access_url → clicking it opens the full project
           (Swagger UI / dashboard).
        4. Build canonical LHS URL (domain-based, for production).
        5. Return user_ref_no + both URLs + server metadata.
        """
        user_code = request.payload_identifier.user_code

        # ── Get server IP dynamically (reuses existing helper) ───────────────
        server_ip = get_local_ip()          # from app.utils.helpers
        port      = settings.app_port       # from .env via settings
        prefix    = settings.api_prefix     # from .env via settings

        # ── Build IP-based access URL ─────────────────────────────────────────
        # Clicking this URL opens the full project (Swagger UI)
        # Format: http://{LOCAL_IP}:{PORT}{API_PREFIX}/docs
        access_url = build_ip_access_url(
            ip=server_ip,
            port=port,
            api_prefix=prefix,
            endpoint=_SWAGGER_ENDPOINT,     # "docs" → opens Swagger UI
        )

        # ── Build canonical LHS URL (production domain-based) ─────────────────
        canonical_url = build_canonical_url(_ENDPOINT_SEGMENT)

        logger.info(
            "Frontend mode | user_code={uc} | user_ref_no={ref} "
            "| server_ip={ip} | access_url={url}",
            uc=user_code,
            ref=user_ref_no,
            ip=server_ip,
            url=access_url,
        )

        return FrontendJsonResponse(
            success=True,
            message=(
                f"Frontend mode processed successfully. "
                f"Click access_url to open the full project dashboard."
            ),
            user_ref_no=user_ref_no,
            user_code=user_code,
            access_url=access_url,          # http://192.168.x.x:8000/api/v1/docs
            canonical_url=canonical_url,    # https://ai.lighthouseindia.com/...
            server_ip=server_ip,
            port=port,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # DB helper — fetch user_ref_no by user_code (read-only)
    # ─────────────────────────────────────────────────────────────────────────

    async def _fetch_user_ref_no(self, user_code: str) -> str:
        """
        Fetch the most recent user_ref_no for the given user_code
        from the payloads table (read-only).
        Raises ValueError if no record exists for this user_code.
        """
        result = await self._db.execute(
            select(Payload.user_ref_no)
            .where(Payload.user_code == user_code)
            .order_by(desc(Payload.created_at))
            .limit(1)
        )
        user_ref_no = result.scalar_one_or_none()

        if user_ref_no is None:
            raise ValueError(
                f"No payload record found for user_code='{user_code}'. "
                "Please submit a payload via POST /api/v1/payload first."
            )

        logger.debug(
            "user_ref_no resolved | user_code={uc} | user_ref_no={ref}",
            uc=user_code,
            ref=user_ref_no,
        )
        return user_ref_no

    # ─────────────────────────────────────────────────────────────────────────
    # AI answer generation
    # ─────────────────────────────────────────────────────────────────────────

    async def _generate_ai_answer(
        self,
        optimized_prompt: str,
        file_context: str | None,
        provider,
        model: str,
    ) -> tuple[str, dict[str, int]]:
        """
        Send the OPTIMIZED prompt to the AI provider and return a
        comprehensive, context-aware answer.
        """
        answer_system_prompt = (
            "You are a highly knowledgeable AI assistant with deep expertise "
            "across technology, business, science, and general knowledge.\n\n"
            "Your task is to answer the user's question accurately, completely, "
            "and helpfully — exactly as a world-class GPT assistant would.\n\n"
            "Guidelines:\n"
            "1. Read the question carefully and answer every part of it.\n"
            "2. Adapt response length to complexity: short factual questions get "
            "concise answers; complex analytical questions get detailed explanations.\n"
            "3. Use structured formatting (numbered steps, bullet points, sections) "
            "when it improves clarity.\n"
            "4. If file context is provided, integrate it into your answer.\n"
            "5. Be accurate, precise, and avoid hallucination.\n"
            "6. Do not repeat the question back — go straight to the answer."
        )

        # Build message with optional file context
        if file_context:
            user_content = (
                "=== CONTEXT FROM UPLOADED FILE ===\n"
                f"{file_context.strip()}\n\n"
                "=== QUESTION ===\n"
                f"{optimized_prompt.strip()}"
            )
        else:
            user_content = optimized_prompt.strip()

        messages = [{"role": "user", "content": user_content}]

        raw_result = await self._call_provider_with_system(
            provider=provider,
            model=model,
            system_prompt=answer_system_prompt,
            messages=messages,
        )

        ai_text = raw_result.get("optimized_prompt", "").strip()
        tokens  = {
            "input":  raw_result.get("input_tokens", 0),
            "output": raw_result.get("output_tokens", 0),
        }
        return ai_text, tokens

    async def _call_provider_with_system(
        self,
        provider,
        model: str,
        system_prompt: str,
        messages: list[dict],
    ) -> dict[str, Any]:
        """
        Call the provider's _call_api with a custom system prompt.
        Temporarily patches _SYSTEM_PROMPT on the instance.
        """
        original_system = provider._SYSTEM_PROMPT
        try:
            provider._SYSTEM_PROMPT = system_prompt
            result = await provider._call_api(messages=messages, model=model)
        finally:
            provider._SYSTEM_PROMPT = original_system
        return result

    # ─────────────────────────────────────────────────────────────────────────
    # File parsing helper (base64)
    # ─────────────────────────────────────────────────────────────────────────

    async def _parse_base64_file(
        self, file_base64: str, file_name: str
    ) -> str:
        """
        Decode a base64-encoded file and extract its text content
        by reusing the existing file_parser logic via a mock UploadFile.
        """
        try:
            if "," in file_base64:
                file_base64 = file_base64.split(",", 1)[1]
            raw_bytes = base64.b64decode(file_base64)
        except Exception as exc:
            raise ValueError(
                f"Invalid base64 encoding for file '{file_name}': {exc}"
            ) from exc

        mock_file = _MockUploadFile(
            filename=file_name,
            content=raw_bytes,
            content_type=_mime_from_filename(file_name),
        )

        from app.optimize.file_parser import extract_text_from_file
        return await extract_text_from_file(mock_file)  # type: ignore[arg-type]

    # ─────────────────────────────────────────────────────────────────────────
    # Model resolution
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _resolve_model(model: str, provider_name: str) -> str:
        """
        If caller passed a bare provider alias ('groq', 'openai', 'anthropic'),
        substitute the configured default model from settings.
        """
        aliases = {"groq", "openai", "anthropic"}
        if model.strip().lower() in aliases:
            attr     = f"{provider_name}_default_model"
            resolved = getattr(settings, attr, model)
            logger.debug(
                "Model alias '{a}' resolved to '{r}'", a=model, r=resolved
            )
            return resolved
        return model


# ── Mock UploadFile ───────────────────────────────────────────────────────────

class _MockUploadFile:
    """
    Minimal duck-type of FastAPI's UploadFile so we can pass base64-decoded
    bytes through the existing extract_text_from_file() without modification.
    """

    def __init__(self, filename: str, content: bytes, content_type: str) -> None:
        self.filename     = filename
        self.content_type = content_type
        self._content     = content

    async def read(self) -> bytes:
        return self._content


# ── MIME type helper ──────────────────────────────────────────────────────────

def _mime_from_filename(filename: str) -> str:
    """Derive MIME type from file extension for the mock UploadFile."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return {
        "txt":  "text/plain",
        "md":   "text/markdown",
        "csv":  "text/csv",
        "json": "application/json",
        "pdf":  "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "doc":  "application/msword",
    }.get(ext, "application/octet-stream")