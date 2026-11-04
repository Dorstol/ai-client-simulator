from __future__ import annotations

from ipaddress import IPv4Network, IPv6Network, ip_network

from pydantic import Field, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "change-me-in-production"


class InsecureSettings(RuntimeError):
    pass


def parse_networks(value: str) -> list[IPv4Network | IPv6Network]:
    return [ip_network(part.strip(), strict=False) for part in value.split(",") if part.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "dev" relaxes the startup checks below and enables POST /billing/dev-upgrade.
    env: str = "prod"

    postgres_host: str = "localhost"
    postgres_port: int = 5433
    postgres_user: str = "freelance"
    postgres_password: str = "freelance"
    postgres_db: str = "freelance"
    postgres_test_db: str = "freelance_test"

    llm_model: str = "claude-haiku-5-5"
    anthropic_api_key: str = ""
    max_chat_messages: int = 60
    client_reply_min_delay_seconds: int = 15
    client_reply_max_delay_seconds: int = 1800

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"
    jwt_secret_key: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    frontend_url: str = "http://localhost:3000"

    email_enabled: bool = False
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "noreply@localhost"
    smtp_use_tls: bool = True

    job_processor_poll_interval: float = 0.1
    max_concurrent_jobs: int = 10
    max_parallel_orders: int = 3
    # Orders a user may apply to per calendar month (UTC), by effective plan.
    plan_limits: dict[str, int] = {"free": 3, "pro": 20}
    client_patience_hours: int = 24
    late_grace_hours: int = 48
    job_retry_intervals: str = "10,30,60,120,240,240,240,240,240,240"
    # Deny-only: extra addresses the delivery checker must never reach (for example the
    # server's own public IPs). It adds to the built-in rules and cannot relax them.
    checker_deny_ips: str = ""
    # Delivery checks run in a child process (Ruling 25): its wall-clock budget, how many run
    # at once per worker process, and the data-segment cap of the child's Python (Linux only).
    checker_timeout_seconds: float = Field(default=90.0, gt=0)
    checker_max_concurrency: int = Field(default=2, gt=0)
    checker_memory_limit_mb: int = Field(default=1024, gt=0)
    # Chromium's own sandbox. Containers without user namespaces cannot start it: set false
    # there and rely on the container boundary instead.
    checker_chromium_sandbox: bool = True

    @field_validator("plan_limits")
    @classmethod
    def _plan_limits_cover_all_plans(cls, value: dict[str, int]) -> dict[str, int]:
        missing = {"free", "pro"} - value.keys()
        if missing:
            raise ValueError(f"PLAN_LIMITS is missing plans: {sorted(missing)}")
        return value

    @field_validator("checker_deny_ips")
    @classmethod
    def _deny_ips_are_networks(cls, value: str) -> str:
        if any(not part.strip() for part in value.split(",")) and value.strip():
            raise ValueError("CHECKER_DENY_IPS has an empty entry")
        parse_networks(value)
        return value

    def insecure_settings(self) -> list[str]:
        """Settings a non-dev process must not run with."""
        if self.env == "dev":
            return []
        problems: list[str] = []
        if self.jwt_secret_key.strip() in ("", DEFAULT_JWT_SECRET):
            problems.append("JWT_SECRET_KEY is empty or the default")
        for name, value in (
            ("ANTHROPIC_API_KEY", self.anthropic_api_key),
            ("GOOGLE_CLIENT_ID", self.google_client_id),
            ("GOOGLE_CLIENT_SECRET", self.google_client_secret),
        ):
            if not value.strip():
                problems.append(f"{name} is empty")
        return problems

    def ensure_safe_to_run(self) -> None:
        """Called when the API or the worker starts (not at import, so tests, migrations and the
        library CLI keep working with local defaults)."""
        problems = self.insecure_settings()
        if problems:
            raise InsecureSettings(
                f"Refusing to start with ENV={self.env}: {'; '.join(problems)}. "
                "Set real values, or ENV=dev for local development."
            )

    @property
    def checker_deny_networks(self) -> list[IPv4Network | IPv6Network]:
        return parse_networks(self.checker_deny_ips)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        return self._url(self.postgres_db)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def test_database_url(self) -> str:
        return self._url(self.postgres_test_db)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def retry_intervals(self) -> list[int]:
        return [int(part) for part in self.job_retry_intervals.split(",") if part.strip()]

    def _url(self, database: str) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{database}"
        )


settings = Settings()
