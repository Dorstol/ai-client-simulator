from __future__ import annotations

from fastapi import APIRouter, FastAPI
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
