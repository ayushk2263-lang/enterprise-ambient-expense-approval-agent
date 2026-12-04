"""Application settings.

Every value is environment-driven. Secrets have **no** insecure defaults: a
missing ``DATABASE_URL`` or ``JWT_SECRET`` makes the process fail at startup
rather than silently run with a guessable value.

Values are read from (in order of precedence):
1. real process environment (Docker Compose, systemd, cloud runtime)
2. ``ExpensIQ/backend/.env`` (optional, developer-local)
3. ``ExpensIQ/.env`` (the single documented env file)

See ``ExpensIQ/.env.example`` for every supported variable.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# ExpensIQ/backend/app/core/config.py -> ExpensIQ/
EXPENSIQ_ROOT = Path(__file__).resolve().parents[3]

DEFAULT_CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
#: Receipt types accepted by the upload endpoint (content is sniffed, not trusted).
DEFAULT_UPLOAD_TYPES = (
    "image/jpeg",
    "image/png",
    "application/pdf",
)

ASYNC_PG_SCHEME = "postgresql+asyncpg://"


def _split_csv(value: object) -> object:
    """Allow list settings to be written as comma-separated env values."""
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    """Runtime configuration for the ExpensIQ API process."""

    model_config = SettingsConfigDict(
        env_file=(str(EXPENSIQ_ROOT / ".env"), str(EXPENSIQ_ROOT / "backend" / ".env")),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application -----------------------------------------------------
    app_name: str = "ExpensIQ"
    version: str = "0.1.0"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False

    api_v1_prefix: str = "/api/v1"
    docs_enabled: bool = True
    """OpenAPI/Swagger are disabled in production via ``DOCS_ENABLED=false``."""

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    # ``NoDecode`` keeps pydantic-settings from JSON-decoding these values, so
    # plain comma-separated env strings keep working alongside JSON arrays.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(DEFAULT_CORS_ORIGINS)
    )
    trusted_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    """Empty means TrustedHostMiddleware is not installed (local development)."""

    trusted_proxies: Annotated[list[str], NoDecode] = Field(default_factory=list)
    """CIDRs of reverse proxies whose ``X-Forwarded-For`` may be trusted.

    Empty means the header is ignored entirely and the socket peer address is
    used. A trusted proxy chain is walked from the right so a client cannot
    spoof its own address by prepending entries.
    """

    # --- Database --------------------------------------------------------
    database_url: str = Field(
        description="Async PostgreSQL DSN, e.g. postgresql+asyncpg://user:pass@host:5432/expensiq"
    )
    expensiq_schema: str = "expensiq"
    adk_schema: str = "adk"
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=5, ge=0, le=100)
    db_pool_timeout_seconds: float = Field(default=30.0, gt=0)
    db_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    db_echo: bool = False

    # --- Authentication ---------------------------------------------------
    jwt_secret: str = Field(
        min_length=32,
        description="HS256 signing key; generate with secrets.token_urlsafe(48)",
    )
    jwt_algorithm: Literal["HS256", "RS256"] = "HS256"
    jwt_issuer: str = "expensiq"
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=120)
    refresh_token_ttl_days: int = Field(default=7, ge=1, le=90)
    max_login_attempts: int = Field(default=5, ge=1, le=50)
    lockout_minutes: int = Field(default=15, ge=1, le=1440)

    cookie_secure: bool = False
    """Must be true in production (enforced by the validator below)."""
    cookie_domain: str | None = None
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # --- Business limits ---------------------------------------------------
    max_receipts_per_expense: int = Field(default=10, ge=1, le=50)
    expense_number_prefix: str = "EXP"

    # --- Rate limiting -----------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_backend: Literal["memory", "redis"] = "memory"
    """``memory`` is single-process only: with more than one API replica a
    shared backend (``redis``) is required (see docs/SECURITY.md)."""
    redis_url: str | None = None
    """Required when ``RATE_LIMIT_BACKEND=redis``."""
    rate_limit_login_per_minute: int = Field(default=10, ge=1, le=10000)
    rate_limit_refresh_per_minute: int = Field(default=30, ge=1, le=10000)
    rate_limit_expense_per_minute: int = Field(default=20, ge=1, le=10000)
    rate_limit_upload_per_minute: int = Field(default=20, ge=1, le=10000)
    rate_limit_admin_per_minute: int = Field(default=120, ge=1, le=10000)
    rate_limit_pubsub_per_minute: int = Field(default=600, ge=1, le=10000)

    # --- Data retention ----------------------------------------------------
    refresh_token_retention_days: int = Field(default=30, ge=1, le=3650)
    """Expired/revoked refresh tokens are purged after this many days."""
    token_cleanup_interval_seconds: int = Field(default=3600, ge=60, le=86400)
    agent_session_retention_days: int = Field(default=90, ge=1, le=3650)
    """Transient AI session records are pruned after this period; financial
    audit records are never pruned by this setting."""

    # --- PII minimization ---------------------------------------------------
    pii_redaction_enabled: bool = True
    """Redact emails, phone numbers, card numbers and identifiers before the
    description is sent to the model and in structured logs."""

    # --- Agent integration ------------------------------------------------
    agent_client: Literal["tier_b", "tier_a"] = "tier_b"
    """``tier_b`` = durable DatabaseSessionService adapter (production target).
    ``tier_a`` = HTTP adapter against the original app (development fallback)."""

    agent_worker_url: str = "http://agent-worker:8100"
    agent_worker_timeout_seconds: float = Field(default=60.0, gt=0)
    agent_http_base_url: str | None = None
    """Base URL of the original ADK app, used only when ``agent_client=tier_a``."""
    agent_worker_secret: str | None = None
    """Shared secret for the internal agent-worker (>=32 chars). Required in
    production. Rotated by setting a new value in both services."""

    agent_max_concurrent_runs: int = Field(default=5, ge=1, le=50)
    enable_background_processor: bool = True

    # Model credentials are NOT configured here: they belong to the isolated
    # agent-worker only (audit blocker B3). The API must never import or
    # initialize the original ADK agent.

    # --- File uploads -----------------------------------------------------
    upload_storage_backend: Literal["local", "gcs"] = "local"
    upload_local_dir: str = "./var/uploads"
    upload_gcs_bucket: str | None = None
    upload_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    upload_allowed_content_types: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(DEFAULT_UPLOAD_TYPES)
    )

    # --- Receipt malware scanning ------------------------------------------
    receipt_scanning_backend: Literal["clamav", "local", "disabled"] = "local"
    """``clamav`` is the only backend permitted in production: it streams the
    uploaded bytes to a ClamAV ``clamd`` daemon. ``local`` is a heuristic
    signature scanner for development and defence in depth — it is *not* an
    anti-virus engine. ``disabled`` is rejected in production, and ``local`` is
    rejected there too so heuristic scanning can never silently stand in for a
    real engine."""
    receipt_scanning_required: bool = True
    """When true (mandatory in production) the API reports itself unready while
    the scanner is unavailable, so an orchestrator stops routing traffic to an
    instance that cannot scan receipts. Receipt *acceptance* always requires a
    clean verdict, whatever this flag says."""
    receipt_scanner_host: str = "clamav"
    receipt_scanner_port: int = Field(default=3310, ge=1, le=65535)
    receipt_scanner_timeout_seconds: float = Field(default=15.0, gt=0, le=300)
    receipt_scanner_health_cache_seconds: float = Field(default=5.0, ge=0, le=300)
    receipt_scanner_max_bytes: int | None = Field(default=None, ge=1)
    """Scanner size ceiling. Defaults to ``upload_max_bytes``."""

    # --- Pub/Sub ----------------------------------------------------------
    pubsub_project_id: str | None = None
    pubsub_topic: str = "expensiq-expenses"
    pubsub_subscription: str = "expensiq-expenses-push"
    pubsub_push_audience: str | None = None
    """Expected ``aud`` claim of the Pub/Sub push OIDC token."""
    pubsub_push_service_account: str | None = None
    """Expected ``email`` claim of the Pub/Sub push OIDC token."""

    pubsub_push_secret: str | None = None
    """Shared secret alternative (``X-ExpensIQ-Event-Secret``)."""
    pubsub_push_require_auth: bool = True
    """Fail closed: without a verified OIDC token or shared secret the push
    endpoint answers 503 rather than processing the message. May only be
    disabled in development."""

    # --- Frontend ---------------------------------------------------------
    frontend_url: str = "http://localhost:5173"

    @field_validator(
        "cors_origins",
        "trusted_hosts",
        "trusted_proxies",
        "upload_allowed_content_types",
        mode="before",
    )
    @classmethod
    def _coerce_csv(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("agent_worker_secret")
    @classmethod
    def _worker_secret_strength(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if len(value) < 32:
            raise ValueError("AGENT_WORKER_SECRET must be at least 32 characters")
        return value

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, value: str) -> str:
        if not value.startswith(ASYNC_PG_SCHEME):
            raise ValueError(
                "DATABASE_URL must use the asyncpg driver "
                f"('{ASYNC_PG_SCHEME}user:password@host:5432/expensiq'); got scheme "
                f"'{value.split('://', 1)[0]}'"
            )
        return value

    @field_validator("api_v1_prefix")
    @classmethod
    def _normalise_prefix(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("API_V1_PREFIX must start with '/'")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _enforce_secure_cookies_in_production(self) -> Settings:
        if self.environment == "production" and not self.cookie_secure:
            raise ValueError(
                "COOKIE_SECURE must be true when ENVIRONMENT=production: session "
                "cookies must never travel over plain HTTP."
            )
        return self

    @model_validator(mode="after")
    def _enforce_production_security_controls(self) -> Settings:
        if self.environment != "production":
            return self
        if self.receipt_scanning_backend == "disabled":
            raise ValueError(
                "RECEIPT_SCANNING_BACKEND=disabled is not permitted in production: "
                "every uploaded receipt must be scanned."
            )
        if self.receipt_scanning_backend != "clamav":
            raise ValueError(
                "RECEIPT_SCANNING_BACKEND must be 'clamav' in production: the local "
                "scanner is a heuristic signature check, not an anti-virus engine, "
                "and must never stand in for one. Deploy the ClamAV service and set "
                "RECEIPT_SCANNER_HOST/RECEIPT_SCANNER_PORT accordingly."
            )
        if not self.receipt_scanning_required:
            raise ValueError(
                "RECEIPT_SCANNING_REQUIRED must be true in production so the API "
                "reports itself unready while receipt scanning is unavailable."
            )
        if not self.pubsub_push_require_auth:
            raise ValueError(
                "PUBSUB_PUSH_REQUIRE_AUTH must be true in production: an "
                "unauthenticated ingestion endpoint accepts forged events."
            )
        if self.pubsub_push_audience and not self.pubsub_push_service_account:
            raise ValueError(
                "PUBSUB_PUSH_SERVICE_ACCOUNT must be set alongside "
                "PUBSUB_PUSH_AUDIENCE so the push identity is verified."
            )
        if self.rate_limit_enabled and self.rate_limit_backend == "memory":
            raise ValueError(
                "RATE_LIMIT_BACKEND=memory is single-process only and is refused in "
                "production. Configure RATE_LIMIT_BACKEND=redis (REDIS_URL) so limits "
                "hold across API replicas."
            )
        if self.rate_limit_backend == "redis" and not self.redis_url:
            raise ValueError("REDIS_URL is required when RATE_LIMIT_BACKEND=redis.")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def environment_tag(self) -> str:
        return self.environment.upper()

    def sqlalchemy_connect_args(self) -> dict[str, object]:
        """asyncpg connection arguments shared by the engine."""
        args: dict[str, object] = {
            "timeout": self.db_connect_timeout_seconds,
            # Upgrade-safe: pin timezone and schema resolution for every connection.
            "server_settings": {
                "timezone": "UTC",
                "search_path": f"{self.expensiq_schema},public",
                "application_name": f"expensiq-api-{self.environment}",
            },
        }
        # Managed providers such as Neon require TLS. When the DSN asks for it
        # (sslmode=require / ssl=require) forward the equivalent asyncpg option
        # so the connection actually negotiates TLS instead of failing.
        lowered = self.database_url.lower()
        if "sslmode=require" in lowered or "ssl=require" in lowered:
            args["ssl"] = "require"
        return args


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor (one instance per process)."""
    return Settings()  # type: ignore[call-arg]  # values come from env


def clear_settings_cache() -> None:
    """Test helper: force re-reading of the environment."""
    get_settings.cache_clear()
