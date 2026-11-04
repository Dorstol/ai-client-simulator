from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from src.main import app, render_llms_txt


class ProbeCreate(BaseModel):
    title: str
    budget_cents: int


class ProbeResponse(BaseModel):
    id: str
    title: str


def build_probe_app() -> FastAPI:
    router = APIRouter()

    @router.get("/probe/{probe_id}", response_model=ProbeResponse)
    async def get_probe(probe_id: int, verbose: bool = False) -> ProbeResponse:
        return ProbeResponse(id=str(probe_id), title="x")

    @router.post("/probe", response_model=ProbeResponse, status_code=201)
    async def create_probe(body: ProbeCreate) -> ProbeResponse:
        return ProbeResponse(id="1", title=body.title)

    probe_app = FastAPI(title="Probe")
    probe_app.include_router(router)
    return probe_app


async def test_llms_txt_endpoint_serves_markdown() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/llms.txt")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert "/llms.txt" not in app.openapi()["paths"]


def test_llms_txt_documents_paths_parameters_body_and_responses() -> None:
    text = render_llms_txt(build_probe_app())

    assert "/probe/{probe_id}" in text
    assert "/probe" in text
    assert "probe_id" in text and "path" in text and "integer" in text
    assert "verbose" in text and "query" in text
    assert "application/json" in text
    assert "title" in text and "budget_cents" in text
    assert "201" in text and "200" in text
    assert "ProbeResponse" in text or "id" in text


def test_real_app_llms_txt_documents_auth_me() -> None:
    assert "/api/v1/auth/me" in render_llms_txt(app)


def section(text: str, heading: str) -> str:
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start:] if end == -1 else text[start:end]


def test_llms_txt_marks_operations_that_need_a_bearer_token() -> None:
    bearer = HTTPBearer(auto_error=False)
    router = APIRouter()

    @router.get("/private")
    async def private(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> dict[str, str]:
        return {}

    @router.get("/public")
    async def public() -> dict[str, str]:
        return {}

    probe_app = FastAPI(title="Probe")
    probe_app.include_router(router)

    text = render_llms_txt(probe_app)

    required = "Auth: `Authorization: Bearer <access_token>` required"
    assert required in section(text, "## GET /private")
    assert "Auth: none" in section(text, "## GET /public")


def test_real_app_llms_txt_documents_auth_per_operation() -> None:
    text = render_llms_txt(app)

    assert "Authorization: Bearer" in section(text, "## GET /api/v1/auth/me")
    assert "Authorization: Bearer" in section(text, "## POST /api/v1/orders/{order_id}/messages")
    assert "Auth: none" in section(text, "## POST /api/v1/auth/refresh")
    assert "Auth: none" in section(text, "## GET /api/v1/public/portfolios/{slug}")


def test_llms_txt_documents_the_error_envelope_and_codes() -> None:
    text = render_llms_txt(app)

    errors = section(text, "## Errors")
    assert '{"detail": {"code": "<CODE>", "message": "<text>"}}' in errors
    assert "VALIDATION_ERROR" in errors and "INTERNAL_ERROR" in errors
    assert "UPPER_SNAKE_CASE" in errors
    assert "TOKEN_INVALID" in errors and "/api/v1/auth/refresh" in errors
    authentication = section(text, "## Authentication")
    assert "POST /api/v1/auth/google/callback" in authentication


def test_llms_txt_describes_422_as_the_validation_envelope() -> None:
    text = render_llms_txt(app)

    login = section(text, "## POST /api/v1/auth/google/callback")
    assert "- `422`: VALIDATION_ERROR envelope (see Errors)" in login
    assert "array[{loc" not in text
