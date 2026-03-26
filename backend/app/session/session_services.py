"""
LHSGPT - Session Management: Service
═══════════════════════════════════════════════════════════════════════
All session business logic lives here.
The service is the ONLY layer that writes to user_sessions.

Key design decisions
────────────────────
• One session = one browser tab = one UUID (session_id).
• Switching tabs means the client sends a DIFFERENT session_id.
  The server never mixes data between sessions.
• user_ref_no is always READ from the payloads table (never trusted
  from the client) — same pattern as JsonResponseService.
• File bytes are NEVER stored; only extracted text is persisted.
• The AI pipeline (optimize → answer) is reused from existing
  providers via the same _call_provider_with_system pattern.
• TTL defaults to SESSION_TTL_HOURS (24 h); override in .env.
• Expired sessions are cleaned up by expire_old_sessions() which
  can be called from a scheduled task or startup hook.

Public API
──────────
  create_session(request)                → SessionResponse
  get_session(session_id)                → SessionResponse | None
  process_session(session_id, request)   → SessionResponse
  close_session(session_id, reason)      → SessionResponse
  list_sessions(page, page_size, ...)    → PaginatedSessionResponse
  get_sessions_by_user(user_code, ...)   → list[SessionSummaryResponse]
  expire_old_sessions()                  → int   (rows updated)
  delete_session(session_id)             → bool
═══════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import base64
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logger import logger
from app.optimize.base_provider import OptimizeResult
from app.optimize.providers import get_provider
from app.payload.payload_models import Payload
from app.session.session_models import SessionMode, SessionStatus, UserSession
from app.session.session_schemas import (
    CloseSessionRequest,
    CreateSessionRequest,
    PaginatedSessionResponse,
    ProcessSessionRequest,
    SessionResponse,
    SessionSummaryResponse,
)

settings = get_settings()

# ── Config ────────────────────────────────────────────────────────────────────
# Default session TTL — override via SESSION_TTL_HOURS in .env
_DEFAULT_TTL_HOURS: int = int(getattr(settings, "session_ttl_hours", 24))


class SessionService:
    """
    All session DB operations and AI orchestration.
    Receives AsyncSession via constructor (dependency inversion).
    No state is held on the instance beyond the DB session.
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # =========================================================================
    # CREATE
    # =========================================================================

    async def create_session(
        self, request: CreateSessionRequest
    ) -> SessionResponse:
        """
        Create a new session for a browser tab.

        Steps
        -----
        1. Resolve user_ref_no from DB by user_code.
        2. Parse file if provided (base64 → text).
        3. If mode=BACKEND and raw_prompt present → run AI pipeline.
        4. Persist session row.
        5. Return full SessionResponse.
        """
        identifier = request.payload_identifier
        pd         = request.payload_data
        user_code  = identifier.user_code

        logger.info(
            "SessionService.create | mode={mode} | user_code={uc}",
            mode=pd.mode,
            uc=user_code,
        )

        # ── 1. Resolve user_ref_no ────────────────────────────────────────────
        user_ref_no = await self._fetch_user_ref_no(user_code)

        # ── 2. Parse file if provided ─────────────────────────────────────────
        file_context_text: str | None = None
        if pd.file_base64 and pd.file_name:
            file_context_text = await self._parse_base64_file(
                pd.file_base64, pd.file_name
            )

        # ── 3. AI pipeline (BACKEND with prompt) ──────────────────────────────
        ai_fields: dict[str, Any] = {}
        if pd.mode == SessionMode.BACKEND and pd.raw_prompt and pd.raw_prompt.strip():
            if not pd.model_provider:
                raise ValueError("'model_provider' is required for BACKEND mode.")
            ai_fields = await self._run_ai_pipeline(
                raw_prompt        = pd.raw_prompt.strip(),
                model_key         = pd.model_name or pd.model_provider,
                file_context_text = file_context_text,
            )

        # ── 4. Build canonical URL (FRONTEND) ─────────────────────────────────
        canonical_url: str | None = None
        if pd.mode == SessionMode.FRONTEND:
            from app.json_response.json_schemas import build_canonical_url
            canonical_url = build_canonical_url("prompt-process")

        # ── 5. Compute expiry ─────────────────────────────────────────────────
        now        = datetime.now(tz=timezone.utc)
        expires_at = now + timedelta(hours=_DEFAULT_TTL_HOURS)

        # ── 6. Persist ────────────────────────────────────────────────────────
        session = UserSession(
            # identity
            user_code        = user_code,
            user_ref_no      = user_ref_no,
            # mode / state
            mode             = pd.mode,
            status           = SessionStatus.ACTIVE,
            is_active        = True,
            # client info
            calling_app_name = identifier.calling_app_name,
            group_code       = identifier.group_code,
            appkey           = identifier.appkey,
            user_timestamp   = identifier.user_timestamp,
            client_ip        = identifier.client_ip,
            client_hostname  = identifier.client_hostname,
            client_browser   = identifier.client_browser,
            # file
            file_name         = pd.file_name if pd.file_base64 else None,
            file_context_text = file_context_text,
            has_file_context  = file_context_text is not None,
            # AI result
            raw_prompt       = pd.raw_prompt,
            optimized_prompt = ai_fields.get("optimized_prompt"),
            ai_response      = ai_fields.get("ai_response"),
            model_provider   = ai_fields.get("model_provider"),
            model_name       = ai_fields.get("model_name"),
            input_tokens     = ai_fields.get("input_tokens", 0),
            output_tokens    = ai_fields.get("output_tokens", 0),
            # frontend
            canonical_url    = canonical_url,
            # lifecycle
            last_accessed_at = now,
            expires_at       = expires_at,
            extra_data       = {},
        )

        self._db.add(session)
        await self._db.flush()
        await self._db.refresh(session)

        logger.info(
            "Session created | id={id} | user_code={uc} | mode={mode}",
            id=session.id,
            uc=user_code,
            mode=pd.mode,
        )

        return SessionResponse.from_orm(session)

    # =========================================================================
    # READ (single)
    # =========================================================================

    async def get_session(
        self, session_id: uuid.UUID
    ) -> SessionResponse | None:
        """
        Fetch a single session by its UUID.
        Updates last_accessed_at on every successful read.
        Returns None if not found.
        """
        session = await self._get_orm(session_id)
        if session is None:
            logger.warning("Session not found | id={id}", id=session_id)
            return None

        # Touch last_accessed_at
        await self._touch(session)

        return SessionResponse.from_orm(session)

    # =========================================================================
    # PROCESS (update AI result on existing session)
    # =========================================================================

    async def process_session(
        self,
        session_id: uuid.UUID,
        request:    ProcessSessionRequest,
    ) -> SessionResponse:
        """
        Run (or re-run) the AI pipeline on an EXISTING active session.

        Use this when:
          - Session was created without a prompt and the client now sends one.
          - Client wants to re-process with a different prompt / file.

        Rules
        -----
        • Session must exist and be ACTIVE.
        • Session mode must be BACKEND.
        • If file_base64 is provided, existing file_context_text is replaced.
        • If raw_prompt is omitted, the session's stored raw_prompt is reused
          (handy for re-running with a new file).
        """
        session = await self._get_orm(session_id)
        if session is None:
            raise ValueError(f"Session '{session_id}' not found.")
        if not session.is_active or session.status != SessionStatus.ACTIVE:
            raise ValueError(
                f"Session '{session_id}' is not active "
                f"(status={session.status}). Cannot process."
            )
        if session.mode != SessionMode.BACKEND:
            raise ValueError(
                f"Session '{session_id}' is in FRONTEND mode. "
                "Processing is only available for BACKEND sessions."
            )

        # Resolve effective values (request overrides session)
        raw_prompt     = (request.raw_prompt or session.raw_prompt or "").strip()
        model_provider = request.model_provider or session.model_provider
        model_name     = request.model_name     or session.model_name

        if not raw_prompt:
            raise ValueError(
                "No 'raw_prompt' found on this session or in the request. "
                "Provide 'raw_prompt' to process."
            )
        if not model_provider:
            raise ValueError(
                "No 'model_provider' found on this session or in the request."
            )

        # Parse new file if provided — else reuse stored file_context_text
        file_context_text = session.file_context_text
        file_name         = session.file_name
        if request.file_base64 and request.file_name:
            file_context_text = await self._parse_base64_file(
                request.file_base64, request.file_name
            )
            file_name = request.file_name

        # Run AI pipeline
        model_key = model_name or model_provider
        ai_fields = await self._run_ai_pipeline(
            raw_prompt        = raw_prompt,
            model_key         = model_key,
            file_context_text = file_context_text,
        )

        # Update session columns
        now = datetime.now(tz=timezone.utc)
        session.raw_prompt        = raw_prompt
        session.optimized_prompt  = ai_fields["optimized_prompt"]
        session.ai_response       = ai_fields["ai_response"]
        session.model_provider    = ai_fields["model_provider"]
        session.model_name        = ai_fields["model_name"]
        session.input_tokens      = ai_fields["input_tokens"]
        session.output_tokens     = ai_fields["output_tokens"]
        session.file_context_text = file_context_text
        session.file_name         = file_name
        session.has_file_context  = file_context_text is not None
        session.last_accessed_at  = now
        session.status            = SessionStatus.COMPLETED

        await self._db.flush()
        await self._db.refresh(session)

        logger.info(
            "Session processed | id={id} | model={m}",
            id=session_id,
            m=ai_fields["model_name"],
        )

        return SessionResponse.from_orm(session)

    # =========================================================================
    # CLOSE
    # =========================================================================

    async def close_session(
        self,
        session_id: uuid.UUID,
        request:    CloseSessionRequest | None = None,
    ) -> SessionResponse:
        """
        Mark a session as completed and deactivate it.
        Idempotent — closing an already-closed session is safe.
        """
        session = await self._get_orm(session_id)
        if session is None:
            raise ValueError(f"Session '{session_id}' not found.")

        session.is_active = False
        session.status    = SessionStatus.COMPLETED
        session.last_accessed_at = datetime.now(tz=timezone.utc)

        if request and request.reason:
            existing   = session.extra_data or {}
            session.extra_data = {**existing, "close_reason": request.reason}

        await self._db.flush()
        await self._db.refresh(session)

        logger.info("Session closed | id={id}", id=session_id)
        return SessionResponse.from_orm(session)

    # =========================================================================
    # LIST (paginated)
    # =========================================================================

    async def list_sessions(
        self,
        page:         int = 1,
        page_size:    int = 20,
        user_code:    str | None = None,
        mode:         str | None = None,
        status:       str | None = None,
        active_only:  bool = False,
    ) -> PaginatedSessionResponse:
        """
        Paginated list of sessions with optional filters.

        Filters
        -------
        user_code   : only sessions for this user
        mode        : 'BACKEND' | 'FRONTEND'
        status      : 'active' | 'completed' | 'expired' | 'error'
        active_only : shortcut for status='active' AND is_active=True
        """
        query = select(UserSession).order_by(desc(UserSession.created_at))

        if user_code:
            query = query.where(UserSession.user_code == user_code)
        if mode:
            query = query.where(UserSession.mode == mode.upper())
        if status:
            query = query.where(UserSession.status == status.lower())
        if active_only:
            query = query.where(
                UserSession.is_active == True,
                UserSession.status    == SessionStatus.ACTIVE,
            )

        # Total count
        count_q = select(func.count()).select_from(query.subquery())
        total   = (await self._db.execute(count_q)).scalar_one()

        # Paginate
        offset  = (page - 1) * page_size
        result  = await self._db.execute(query.offset(offset).limit(page_size))
        rows    = result.scalars().all()

        return PaginatedSessionResponse(
            total     = total,
            page      = page,
            page_size = page_size,
            data      = [SessionSummaryResponse.from_orm(r) for r in rows],
        )

    # =========================================================================
    # GET BY USER
    # =========================================================================

    async def get_sessions_by_user(
        self,
        user_code:   str,
        active_only: bool = False,
        limit:       int  = 50,
    ) -> list[SessionSummaryResponse]:
        """
        Return all sessions for a given user_code.
        Useful for showing a user's tab history.
        """
        query = (
            select(UserSession)
            .where(UserSession.user_code == user_code)
            .order_by(desc(UserSession.created_at))
            .limit(limit)
        )
        if active_only:
            query = query.where(
                UserSession.is_active == True,
                UserSession.status    == SessionStatus.ACTIVE,
            )

        result = await self._db.execute(query)
        rows   = result.scalars().all()
        return [SessionSummaryResponse.from_orm(r) for r in rows]

    # =========================================================================
    # EXPIRE (cleanup)
    # =========================================================================

    async def expire_old_sessions(self) -> int:
        """
        Mark all sessions past their expires_at as 'expired'.
        Returns the number of rows updated.

        Call this from:
          - A scheduled APScheduler / Celery task
          - Application startup lifespan hook
          - A management endpoint (POST /session/admin/expire)
        """
        now = datetime.now(tz=timezone.utc)
        stmt = (
            update(UserSession)
            .where(
                UserSession.expires_at  <= now,
                UserSession.is_active   == True,
                UserSession.status      == SessionStatus.ACTIVE,
            )
            .values(
                is_active = False,
                status    = SessionStatus.EXPIRED,
            )
        )
        result = await self._db.execute(stmt)
        count  = result.rowcount
        await self._db.flush()

        if count:
            logger.info("Expired {n} old sessions.", n=count)

        return count

    # =========================================================================
    # DELETE
    # =========================================================================

    async def delete_session(self, session_id: uuid.UUID) -> bool:
        """
        Hard-delete a session record.
        Returns True if deleted, False if not found.
        """
        session = await self._get_orm(session_id)
        if session is None:
            return False
        await self._db.delete(session)
        await self._db.flush()
        logger.info("Session hard-deleted | id={id}", id=session_id)
        return True

    # =========================================================================
    # Private helpers
    # =========================================================================

    async def _get_orm(self, session_id: uuid.UUID) -> UserSession | None:
        """Fetch a raw ORM instance by PK."""
        result = await self._db.execute(
            select(UserSession).where(UserSession.id == session_id)
        )
        return result.scalar_one_or_none()

    async def _touch(self, session: UserSession) -> None:
        """Update last_accessed_at without a full refresh."""
        session.last_accessed_at = datetime.now(tz=timezone.utc)
        await self._db.flush()

    async def _fetch_user_ref_no(self, user_code: str) -> str:
        """
        Read the most recent user_ref_no for user_code from the
        payloads table (read-only — same logic as JsonResponseService).
        """
        result = await self._db.execute(
            select(Payload.user_ref_no)
            .where(Payload.user_code == user_code)
            .order_by(desc(Payload.created_at))
            .limit(1)
        )
        ref = result.scalar_one_or_none()
        if ref is None:
            raise ValueError(
                f"No payload record found for user_code='{user_code}'. "
                "Please submit a payload via POST /api/v1/payload first."
            )
        logger.debug(
            "user_ref_no resolved | user_code={uc} | ref={ref}",
            uc=user_code, ref=ref,
        )
        return ref

    async def _run_ai_pipeline(
        self,
        raw_prompt:        str,
        model_key:         str,
        file_context_text: str | None,
    ) -> dict[str, Any]:
        """
        Two-stage AI pipeline:
          Stage 1 — Optimize the raw prompt.
          Stage 2 — Answer using the optimized prompt.

        Reuses provider instances from the existing provider registry.
        Returns a dict with all AI result fields ready to persist.
        """
        provider       = get_provider(model_key)
        resolved_model = self._resolve_model(model_key, provider.provider_name)

        logger.info(
            "AI pipeline | provider={p} | model={m}",
            p=provider.provider_name, m=resolved_model,
        )

        # Stage 1: Optimize
        optimize_result: OptimizeResult = await provider.optimize(
            prompt       = raw_prompt,
            model        = resolved_model,
            file_context = file_context_text,
        )
        optimized_prompt = optimize_result.optimized_prompt

        # Stage 2: Answer
        answer_system_prompt = (
            "You are a highly knowledgeable AI assistant with deep expertise "
            "across technology, business, science, and general knowledge.\n\n"
            "Your task is to answer the user's question accurately, completely, "
            "and helpfully — exactly as a world-class GPT assistant would.\n\n"
            "Guidelines:\n"
            "1. Read the question carefully and answer every part of it.\n"
            "2. Adapt response length to complexity: short factual questions "
            "   get concise answers; complex analytical questions get detailed "
            "   explanations with structure.\n"
            "3. Use numbered steps, bullet points, or sections when it improves "
            "   clarity.\n"
            "4. If file context is provided, integrate relevant facts into your "
            "   answer naturally.\n"
            "5. Be accurate and precise — avoid hallucination.\n"
            "6. Do not repeat the question — go straight to the answer."
        )

        if file_context_text:
            user_content = (
                "=== CONTEXT FROM UPLOADED FILE ===\n"
                f"{file_context_text.strip()}\n\n"
                "=== QUESTION ===\n"
                f"{optimized_prompt.strip()}"
            )
        else:
            user_content = optimized_prompt.strip()

        messages = [{"role": "user", "content": user_content}]

        # Temporarily patch _SYSTEM_PROMPT for answer generation
        original_system      = provider._SYSTEM_PROMPT
        provider._SYSTEM_PROMPT = answer_system_prompt
        try:
            answer_raw = await provider._call_api(
                messages=messages, model=resolved_model
            )
        finally:
            provider._SYSTEM_PROMPT = original_system

        ai_response   = answer_raw.get("optimized_prompt", "").strip()
        total_input   = optimize_result.input_tokens  + answer_raw.get("input_tokens",  0)
        total_output  = optimize_result.output_tokens + answer_raw.get("output_tokens", 0)

        logger.info(
            "AI pipeline complete | in={i} | out={o}",
            i=total_input, o=total_output,
        )

        return {
            "optimized_prompt": optimized_prompt,
            "ai_response":      ai_response,
            "model_provider":   provider.provider_name,
            "model_name":       optimize_result.model_used,
            "input_tokens":     total_input,
            "output_tokens":    total_output,
        }

    async def _parse_base64_file(
        self, file_base64: str, file_name: str
    ) -> str:
        """
        Decode base64 → bytes → text using the existing file_parser.
        Reuses _MockUploadFile pattern from JsonResponseService.
        """
        try:
            if "," in file_base64:
                file_base64 = file_base64.split(",", 1)[1]
            raw_bytes = base64.b64decode(file_base64)
        except Exception as exc:
            raise ValueError(
                f"Invalid base64 for file '{file_name}': {exc}"
            ) from exc

        from app.json_response.json_service import _MockUploadFile, _mime_from_filename
        from app.optimize.file_parser import extract_text_from_file

        mock = _MockUploadFile(
            filename     = file_name,
            content      = raw_bytes,
            content_type = _mime_from_filename(file_name),
        )
        return await extract_text_from_file(mock)

    @staticmethod
    def _resolve_model(model: str, provider_name: str) -> str:
        """
        Substitute bare provider aliases with the configured default model.
        Mirrors OptimizeService._resolve_model_name exactly.
        """
        if model.strip().lower() in {"groq", "openai", "anthropic"}:
            attr     = f"{provider_name}_default_model"
            resolved = getattr(settings, attr, model)
            logger.debug(
                "Model alias '{a}' → '{r}'", a=model, r=resolved
            )
            return resolved
        return model