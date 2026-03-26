"""
LHSGPT - Core Configuration
═══════════════════════════════════════════════════════════════════════
ALL values come exclusively from the .env file (or real environment
variables in production).  No credential, key, password, or secret
has a hardcoded default here — if a required variable is missing from
.env the application will refuse to start with a clear error message.

Non-sensitive operational defaults (port numbers, pool sizes, log
levels) are the only values that carry Python-side defaults, because
they are safe to expose and convenient for local development.
═══════════════════════════════════════════════════════════════════════
"""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Central settings class.
    Every field without a default MUST be present in .env — pydantic
    will raise a ValidationError at startup if any are missing, which
    prevents the app from running with a broken configuration.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ──────────────────────────────────────────────────────────────────
    # Application  (safe operational defaults — not secrets)
    # ──────────────────────────────────────────────────────────────────
    app_name: str = Field(default="LHSGPT", description="Application display name")
    app_version: str = Field(default="1.0.0")
    app_env: str = Field(default="production")
    app_host: str = Field(default="0.0.0.0")
    app_port: int = Field(default=8000)
    debug: bool = Field(default=False)

    # ──────────────────────────────────────────────────────────────────
    # Database — host/port/name have sane defaults; password MUST come
    # from .env (no default → startup fails if missing)
    # ──────────────────────────────────────────────────────────────────
    db_host: str = Field(default="localhost")
    db_port: int = Field(default=5432)
    db_name: str = Field(default="lhs_chatgpt_db")
    db_user: str = Field(default="lhsgpt_user")
    db_password: str = Field(                        # ← REQUIRED, no default
        ...,
        description="PostgreSQL password. Must be set in .env as DB_PASSWORD.",
    )
    db_pool_size: int = Field(default=10)
    db_max_overflow: int = Field(default=20)
    db_pool_timeout: int = Field(default=30)

    # ──────────────────────────────────────────────────────────────────
    # Security — both REQUIRED, no defaults
    # ──────────────────────────────────────────────────────────────────
    secret_key: str = Field(                         # ← REQUIRED
        ...,
        description="App secret key. Must be set in .env as SECRET_KEY.",
    )
    allowed_origins: str = Field(
        default="http://localhost:3000,http://localhost:8000",
        description="Comma-separated CORS origins.",
    )

    # ──────────────────────────────────────────────────────────────────
    # Logging  (safe defaults)
    # ──────────────────────────────────────────────────────────────────
    log_level: str = Field(default="INFO")
    log_file: str = Field(default="logs/lhsgpt.log")

    # ──────────────────────────────────────────────────────────────────
    # API / app identifiers  (safe defaults)
    # ──────────────────────────────────────────────────────────────────
    api_prefix: str = Field(default="/api/v1")
    calling_app_name: str = Field(default="LHSGPT")
    default_group_code: str = Field(default="LI")
    default_app_key: str = Field(default="LHSGPT")

    # ──────────────────────────────────────────────────────────────────
    # AI Provider API Keys — ALL REQUIRED, no defaults whatsoever.
    # Pydantic raises ValidationError at startup if any are absent.
    # ──────────────────────────────────────────────────────────────────
    groq_api_key: str = Field(
        ...,
        description="Groq Cloud API key. Set GROQ_API_KEY in .env.",
    )
    openai_api_key: str = Field(
        ...,
        description="OpenAI API key. Set OPENAI_API_KEY in .env.",
    )
    anthropic_api_key: str = Field(
        ...,
        description="Anthropic API key. Set ANTHROPIC_API_KEY in .env.",
    )

    # ──────────────────────────────────────────────────────────────────
    # Optimize — default model names per provider (safe defaults,
    # but easily overridden in .env)
    # ──────────────────────────────────────────────────────────────────
    groq_default_model: str = Field(default="llama-3.3-70b-versatile")
    openai_default_model: str = Field(default="gpt-4o")
    anthropic_default_model: str = Field(default="claude-3-5-sonnet-20241022")

    optimize_max_file_bytes: int = Field(
        default=5_242_880,
        description="Maximum upload size in bytes (default 5 MB).",
    )
    optimize_allowed_mimetypes: str = Field(
        default=(
            "text/plain,text/csv,text/markdown,"
            "application/json,application/pdf,"
            "application/vnd.openxmlformats-officedocument"
            ".wordprocessingml.document"
        ),
    )

    # ──────────────────────────────────────────────────────────────────
    # Validators — catch empty-string credentials before the app boots
    # ──────────────────────────────────────────────────────────────────
    @field_validator("groq_api_key", "openai_api_key", "anthropic_api_key", "secret_key", "db_password")
    @classmethod
    def must_not_be_empty(cls, value: str, info) -> str:
        if not value or not value.strip():
            raise ValueError(
                f"'{info.field_name}' is required and must not be empty. "
                f"Add it to your .env file."
            )
        return value.strip()

    # ──────────────────────────────────────────────────────────────────
    # Derived properties — computed from .env values, never hardcoded
    # ──────────────────────────────────────────────────────────────────
    @property
    def database_url(self) -> str:
        """Async SQLAlchemy DSN — built entirely from .env fields."""
        return (
            f"postgresql+asyncpg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def sync_database_url(self) -> str:
        """Sync DSN used by Alembic — built entirely from .env fields."""
        return (
            f"postgresql+psycopg2://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",")]

    @property
    def allowed_mimetypes_list(self) -> list[str]:
        return [m.strip() for m in self.optimize_allowed_mimetypes.split(",")]


@lru_cache()
def get_settings() -> Settings:
    """
    Return a cached singleton of Settings.
    The first call loads and validates the .env file.
    Any missing required variable raises pydantic.ValidationError
    immediately — before any request is ever served.
    """
    return Settings()