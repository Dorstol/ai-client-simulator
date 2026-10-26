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

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"
    jwt_secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    frontend_url: str = "http://localhost:3000"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        return self._url(self.postgres_db)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def test_database_url(self) -> str:
        return self._url(self.postgres_test_db)

    def _url(self, database: str) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{database}"
        )


settings = Settings()
