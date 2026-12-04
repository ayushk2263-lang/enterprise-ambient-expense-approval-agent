"""Worker configuration.

Deliberately separate from the API settings: the worker owns ADK session
persistence and model credentials, and must never inherit or mutate the API
process configuration.

ADK search-path handling (audit blocker B1)
-------------------------------------------
The previously documented DSN suffix ``?options=-csearch_path%3Dadk`` is
rejected by the pinned driver combination: SQLAlchemy forwards ``options`` as a
keyword argument to ``asyncpg.connect()``, which does not accept it
(``TypeError: connect() got an unexpected keyword argument 'options'``).

The supported mechanism is a **plain** async DSN plus
``connect_args={"server_settings": {"search_path": "adk"}}``, which asyncpg
applies as a real PostgreSQL connection parameter. This module is the single
place that produces those arguments, and it rejects any DSN that tries to smuggle
an ``options`` parameter through the URL.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# ExpensIQ/agent-worker/agent_worker/config.py -> ExpensIQ/
EXPENSIQ_ROOT = Path(__file__).resolve().parents[2]

ASYNC_PG_SCHEME = "postgresql+asyncpg://"

#: Characters/queries that would change connection semantics behind our back.
FORBIDDEN_DSN_PARAMETERS = ("options=", "search_path=")


class WorkerSettings(BaseSettings):
    """Runtime configuration for the agent-worker process."""

    model_config = SettingsConfigDict(
        env_file=str(EXPENSIQ_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- ADK session storage (Tier B) -------------------------------------
    agent_session_database_url: str = Field(
        description=(
            "Plain async PostgreSQL DSN (postgresql+asyncpg://…) for ADK's "
            "DatabaseSessionService. Schema pinning is applied via connect_args, "
            "never via a `?options=` query parameter."
        )
    )
    adk_schema: str = "adk"
    adk_pool_size: int = Field(default=5, ge=1, le=50)

    # --- Original agent source (read-only) --------------------------------
    original_agent_root: Path = Field(
        default=Path("/original"),
        description="Directory containing the unmodified `expense_agent` package.",
    )
    agent_app_name: str = "expense_agent"

    # --- LLM / Google Cloud (worker only) ---------------------------------
    gemini_api_key: str | None = None
    google_genai_use_vertexai: bool = False
    google_cloud_project: str | None = None
    google_cloud_location: str = "global"
    gemini_model_name: str | None = None

    # --- Worker HTTP service ----------------------------------------------
    worker_host: str = "0.0.0.0"
    worker_port: int = Field(default=8100, ge=1024, le=65535)
    worker_shared_secret: str | None = Field(
        default=None,
        description=(
            "Shared secret the API presents as X-ExpensIQ-Worker-Secret. Required "
            "to serve HTTP; rotate by setting a new value in both services."
        ),
    )
    worker_secret_header: str = "X-ExpensIQ-Worker-Secret"

    # --- Execution limits --------------------------------------------------
    agent_max_concurrent_runs: int = Field(default=5, ge=1, le=50)
    agent_run_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    agent_request_max_bytes: int = Field(default=64 * 1024, ge=1024, le=1024 * 1024)

    @field_validator("agent_session_database_url")
    @classmethod
    def _require_plain_asyncpg_dsn(cls, value: str) -> str:
        if not value.startswith(ASYNC_PG_SCHEME):
            raise ValueError(
                "AGENT_SESSION_DATABASE_URL must use the asyncpg driver "
                f"('{ASYNC_PG_SCHEME}user:password@host:5432/db'); ADK requires an "
                "async driver"
            )
        lowered = value.lower()
        for forbidden in FORBIDDEN_DSN_PARAMETERS:
            if forbidden in lowered:
                raise ValueError(
                    f"AGENT_SESSION_DATABASE_URL must not contain '{forbidden}'. "
                    "asyncpg rejects the SQLAlchemy `options` parameter; pin the "
                    "ADK schema with connect_args={'server_settings': "
                    "{'search_path': 'adk'}} instead."
                )
        return value

    @field_validator("adk_schema")
    @classmethod
    def _valid_schema(cls, value: str) -> str:
        if not value.replace("_", "").isalnum() or not value.islower():
            raise ValueError(
                "ADK_SCHEMA must be a lowercase PostgreSQL identifier "
                "(letters, digits, underscores)"
            )
        return value

    @field_validator("worker_shared_secret")
    @classmethod
    def _secret_strength(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if len(value) < 32:
            raise ValueError("AGENT_WORKER_SECRET must be at least 32 characters")
        return value

    # --- Derived ----------------------------------------------------------
    def database_connect_args(self) -> dict[str, object]:
        """asyncpg connection arguments that pin the ADK schema.

        This is the *only* supported way to make ADK create its tables inside
        ``adk``; it is applied to every pooled connection by SQLAlchemy.
        """
        args: dict[str, object] = {
            "server_settings": {
                "search_path": self.adk_schema,
                "application_name": "expensiq-agent-worker",
                "timezone": "UTC",
            }
        }
        lowered = self.agent_session_database_url.lower()
        if "sslmode=require" in lowered or "ssl=require" in lowered:
            args["ssl"] = "require"
        return args

    def require_shared_secret(self) -> str:
        if not self.worker_shared_secret:
            raise RuntimeError(
                "AGENT_WORKER_SECRET is not set. The worker refuses to serve "
                "unauthenticated requests; configure a >=32 character shared secret "
                "in both the API and the worker."
            )
        return self.worker_shared_secret


def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()  # type: ignore[call-arg]


__all__ = [
    "ASYNC_PG_SCHEME",
    "FORBIDDEN_DSN_PARAMETERS",
    "WorkerSettings",
    "get_worker_settings",
]
