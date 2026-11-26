"""Application settings.

All configuration comes from environment variables prefixed with ``SECUREC_``
(or a ``.env`` file in the working directory). Production start-up fails fast
when a setting is unsafe; see :meth:`Settings.assert_production_safe`.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-key-not-for-production-use-0000"
DEV_WORKER_TOKEN = "dev-only-worker-token"


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SECUREC_", env_file=".env", extra="ignore")

    env: Literal["development", "test", "production"] = "development"
    institution_name: str = "Demonstration Institute"
    log_level: str = "INFO"

    # Storage
    database_url: str = "sqlite:///./.data/securec-dev.sqlite3"
    # Connections per process: pool_size + max_overflow. With N API processes plus the
    # scheduler and the internal listener, (N + 2) x that must stay below PostgreSQL's
    # max_connections.
    db_pool_size: int = 10
    db_max_overflow: int = 10
    # PostgreSQL only. Without a connection time-out the driver waits 130 s for a
    # database that is down or unreachable, and every request thread waits with it.
    db_connect_timeout_seconds: int = 5
    # Longest wait for a row lock before the request is answered 503 (0 = wait for ever).
    db_lock_timeout_seconds: int = 20
    # A connection that sits inside a transaction doing nothing for this long is
    # closed by the server, so a stuck request cannot hold a row lock for ever (0 = never).
    db_idle_in_transaction_timeout_seconds: int = 120
    redis_url: str | None = None

    # Secrets
    secret_key: str = DEV_SECRET
    worker_token: str = DEV_WORKER_TOKEN

    # Tokens
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 12 * 3600
    # How long a renewal may be repeated by the client that made it, when its answer was
    # lost on the way (0 = never). Only a repeat carrying the same retry key counts.
    refresh_retry_window_seconds: int = 600

    # HTTP
    public_base_url: str = "http://127.0.0.1:8000"
    admin_web_url: str = "http://localhost:5173"
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,app://securec"
    trusted_proxy_count: int = 0
    max_request_bytes: int = 1_048_576
    max_upload_bytes: int = 5_242_880

    # Identity
    allowed_email_domains: str = ""
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_provider_name: str = "Institution account"

    # Client enforcement
    min_client_version: str = "0.1.0"

    # A final submission that reaches the server this many seconds after the
    # deadline is still accepted, to absorb network latency. The deadline
    # sweeper waits the same time before auto-submitting.
    submission_grace_seconds: int = 5
    # A preflight result older than this must be repeated before entry.
    preflight_validity_seconds: int = 900

    # Rate limits (per minute)
    # Sign-in attempts per account or roll number: the brute-force control.
    login_rate_per_minute: int = 10
    # Sign-in attempts per client address. A whole class usually shares one
    # address (campus NAT, a lab's gateway), so this must exceed the class size.
    login_rate_per_address_per_minute: int = 600
    api_rate_per_minute: int = 1200

    # Execution queue
    queue_max_depth: int = 400
    job_running_timeout_seconds: int = 90
    job_max_attempts: int = 2
    worker_stale_seconds: int = 30

    # Password hashing cost (lowered automatically in the test environment)
    argon2_time_cost: int = 3
    argon2_memory_kib: int = 65536
    # Simultaneous Argon2id computations. Peak memory is this times argon2_memory_kib.
    argon2_max_concurrency: int = 4

    # Background scheduler: enable in exactly one process in production.
    run_scheduler: bool = True

    # Serve the worker-facing internal API from the public application.
    # Convenient in development; in production it runs on its own private
    # listener (app.internal_main) and this must be off.
    serve_internal_api: bool = True
    # Create tables on start-up. Development only; production uses Alembic.
    auto_create_schema: bool = False
    # Interactive API documentation at /api/v1/docs.
    docs_enabled: bool = True

    # Demonstration accounts. Rejected in production.
    demo_mode: bool = False

    # Retention defaults (days); examinations may override.
    default_submission_retention_days: int = 365
    default_incident_retention_days: int = 180
    heartbeat_sample_seconds: int = 30

    extra_dev_origins: str = Field(default="", description="Additional CORS origins for development")

    @property
    def origin_list(self) -> list[str]:
        return _split(self.allowed_origins) + _split(self.extra_dev_origins)

    @property
    def email_domain_list(self) -> list[str]:
        return [d.lower().lstrip("@") for d in _split(self.allowed_email_domains)]

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id and self.oidc_client_secret)

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def production_problems(self) -> list[str]:
        """Return the reasons this configuration must not run in production."""
        problems: list[str] = []
        if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
            problems.append("SECUREC_SECRET_KEY must be a random value of at least 32 characters")
        if self.worker_token == DEV_WORKER_TOKEN or len(self.worker_token) < 32:
            problems.append("SECUREC_WORKER_TOKEN must be a random value of at least 32 characters")
        if self.is_sqlite:
            problems.append("SECUREC_DATABASE_URL must point to PostgreSQL")
        if self.demo_mode:
            problems.append("SECUREC_DEMO_MODE must be off")
        if not self.public_base_url.startswith("https://"):
            problems.append("SECUREC_PUBLIC_BASE_URL must use https")
        for origin in self.origin_list:
            if origin == "*":
                problems.append("SECUREC_ALLOWED_ORIGINS must not contain a wildcard")
            elif origin.startswith("http://"):
                problems.append(f"origin {origin} must use https")
        if not self.redis_url:
            problems.append("SECUREC_REDIS_URL is required (shared rate limits and WebSocket fan-out)")
        if self.serve_internal_api:
            problems.append(
                "SECUREC_SERVE_INTERNAL_API must be off; run app.internal_main on a private listener"
            )
        if self.auto_create_schema:
            problems.append("SECUREC_AUTO_CREATE_SCHEMA must be off; apply migrations with Alembic")
        return problems

    def assert_production_safe(self) -> None:
        if not self.is_production:
            return
        problems = self.production_problems()
        if problems:
            raise RuntimeError("Unsafe production configuration:\n  - " + "\n  - ".join(problems))


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.env == "test":
        settings.argon2_time_cost = 1
        settings.argon2_memory_kib = 1024
    return settings


def reset_settings_cache() -> None:
    get_settings.cache_clear()
