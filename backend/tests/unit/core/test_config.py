from __future__ import annotations

import pytest
from src import worker
from src.core.config import DEFAULT_JWT_SECRET, InsecureSettings, Settings, settings
from src.core.jobs.worker import Worker
from src.main import create_app
from src.modules.delivery.checker_runner import CheckerRunner

PRODUCTION_SECRETS = {
    "jwt_secret_key": "a-long-random-production-secret",
    "anthropic_api_key": "sk-ant-test",
    "google_client_id": "client-id.apps.googleusercontent.com",
    "google_client_secret": "google-secret",
}


def make_settings(**values: object) -> Settings:
    return Settings.model_validate({"env": "prod", **PRODUCTION_SECRETS, **values})


def test_production_settings_with_real_secrets_are_accepted() -> None:
    make_settings().ensure_safe_to_run()


def test_dev_settings_may_keep_the_defaults() -> None:
    make_settings(
        env="dev",
        jwt_secret_key=DEFAULT_JWT_SECRET,
        anthropic_api_key="",
        google_client_id="",
        google_client_secret="",
    ).ensure_safe_to_run()


@pytest.mark.parametrize(
    ("field", "value", "named"),
    [
        ("jwt_secret_key", DEFAULT_JWT_SECRET, "JWT_SECRET_KEY"),
        ("jwt_secret_key", "", "JWT_SECRET_KEY"),
        ("anthropic_api_key", "", "ANTHROPIC_API_KEY"),
        ("google_client_id", "", "GOOGLE_CLIENT_ID"),
        ("google_client_secret", " ", "GOOGLE_CLIENT_SECRET"),
    ],
)
def test_non_dev_settings_refuse_defaults_and_missing_secrets(
    field: str, value: str, named: str
) -> None:
    with pytest.raises(InsecureSettings) as caught:
        make_settings(**{field: value}).ensure_safe_to_run()

    assert named in str(caught.value)
    assert "ENV=dev" in str(caught.value)


def test_the_error_lists_every_problem_at_once() -> None:
    insecure = make_settings(
        jwt_secret_key=DEFAULT_JWT_SECRET,
        anthropic_api_key="",
        google_client_id="",
        google_client_secret="",
    )

    with pytest.raises(InsecureSettings) as caught:
        insecure.ensure_safe_to_run()

    for name in ("JWT_SECRET_KEY", "ANTHROPIC_API_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        assert name in str(caught.value)


async def test_api_startup_refuses_insecure_production_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "env", "prod")
    monkeypatch.setattr(settings, "jwt_secret_key", DEFAULT_JWT_SECRET)
    application = create_app("prod")

    with pytest.raises(InsecureSettings):
        async with application.router.lifespan_context(application):
            pass


async def test_worker_startup_refuses_insecure_production_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []

    async def self_check(self: CheckerRunner) -> bool:
        started.append("self_check")
        return True

    async def run_forever(self: Worker) -> None:
        started.append("run_forever")

    monkeypatch.setattr(CheckerRunner, "self_check", self_check)
    monkeypatch.setattr(Worker, "run_forever", run_forever)
    monkeypatch.setattr(settings, "env", "prod")
    monkeypatch.setattr(settings, "anthropic_api_key", "")

    with pytest.raises(InsecureSettings):
        await worker.main()

    assert started == []
