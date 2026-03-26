
"""
LHSGPT - Application Entry Point
Wires together: settings → logging → DB → middleware → routers.
Nothing is hardcoded; all config is read from environment / .env.
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from app.core.config import get_settings
from app.core.logger import logger, setup_logging
from app.database.session import init_db
from app.payload.payload_routes import router as payload_router
from app.utils.helpers import get_local_ip
from app.optimize.optimize_routes import router as optimize_router
from app.json_response.json_routes import router as json_response_router
from app.session.session_routes import router as session_router
import os


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DIR = os.path.join(BASE_DIR, "template")
STATIC_DIR = os.path.join(BASE_DIR, "static")

settings = get_settings()




# ── Lifespan (startup / shutdown) ────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    FastAPI lifespan context manager.
    Code before `yield` runs on startup; code after runs on shutdown.
    """
    setup_logging()
    ip = get_local_ip()
    logger.info("Application running at http://{ip}:{port}",ip=ip, port=settings.app_port,)
    await init_db()
    logger.info("Application ready. Listening on {host}:{port}", host=settings.app_host, port=settings.app_port)

    yield  # ← application runs here

    logger.info("Shutting down {name}...", name=settings.app_name)


# ── Application factory ──────────────────────────────────────────────────────

def create_app() -> FastAPI:
    """
    Application factory — creates and configures the FastAPI instance.
    Use this pattern to support testing (create a fresh app per test).
    """
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Production-grade GPT payload management system.",
        docs_url=f"{settings.api_prefix}/docs",
        redoc_url=f"{settings.api_prefix}/redoc",
        openapi_url=f"{settings.api_prefix}/openapi.json",
        lifespan=lifespan,
    )

    # ── CORS ─────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Request logging middleware ────────────────────────────────────────
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        logger.info(
            "→ {method} {url} | ip={ip}",
            method=request.method,
            url=request.url.path,
            ip=request.client.host if request.client else "unknown",
        )
        response = await call_next(request)
        logger.info(
            "← {method} {url} | status={status}",
            method=request.method,
            url=request.url.path,
            status=response.status_code,
        )
        return response

    # ── Global exception handler ──────────────────────────────────────────
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled exception: {err}", err=str(exc))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"success": False, "message": "Internal server error.", "data": None},
        )

    # ── Routers ───────────────────────────────────────────────────────────
    app.include_router(payload_router, prefix=settings.api_prefix)
    app.include_router(optimize_router, prefix=settings.api_prefix)
    app.include_router(json_response_router, prefix=settings.api_prefix)
    app.include_router(session_router, prefix=settings.api_prefix)

    

    # ── Health check ──────────────────────────────────────────────────────
    @app.get(f"{settings.api_prefix}/health", tags=["Health"])
    async def health_check():
        return {
            "success": True,
            "app": settings.app_name,
            "version": settings.app_version,
            "env": settings.app_env,
        }
    return app
# ── Singleton app instance used by uvicorn ───────────────────────────────────
app = create_app()

# ── Jinja2 Templates ──────────────────────────────────────
templates = Jinja2Templates(directory=TEMPLATE_DIR)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
@app.get("/api/v1/dashboard", include_in_schema=False)  # ← IP URL works here
async def frontend(request: Request):
    return templates.TemplateResponse("index.html", {
        "request": request, "title": settings.app_name,
        "backend_url": "", "version": settings.app_version,
        "server_ip": get_local_ip(), "port": settings.app_port,
    })

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.debug,       # reload only in debug mode
        reload_delay=1.0,
    )

