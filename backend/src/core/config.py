from __future__ import annotations

from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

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
    jwt_secret_key: str = "change-me-in-production"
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
    client_patience_hours: int = 24
    late_grace_hours: int = 48
    job_retry_intervals: str = "10,30,60,120,240,240,240,240,240,240"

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
