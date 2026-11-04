from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, Field
from src.core.exceptions import AppException
from src.main import register_exception_handlers


class Body(BaseModel):
    name: str = Field(max_length=3)


async def test_app_exception_renders_unified_json() -> None:
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/boom")
    async def boom() -> None:
        raise AppException(code="ORDER_NOT_FOUND", message="Order not found", status_code=404)

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        response = await client.get("/boom")

    assert response.status_code == 404
    assert response.json() == {"detail": {"code": "ORDER_NOT_FOUND", "message": "Order not found"}}


async def test_request_validation_error_uses_the_unified_envelope() -> None:
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.post("/items")
    async def create(body: Body) -> None:
        return None

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        response = await client.post("/items", json={"name": "secret-value-too-long"})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "VALIDATION_ERROR"
    assert isinstance(detail["message"], str) and detail["message"]
    assert detail["errors"] == [{"loc": ["body", "name"], "msg": detail["errors"][0]["msg"]}]
    # The rejected input is not echoed back.
    assert "secret-value-too-long" not in response.text


async def test_unhandled_error_is_an_internal_error_without_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/crash")
    async def crash() -> None:
        raise RuntimeError("database password is hunter2")

    transport = ASGITransport(app=test_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/crash")

    assert response.status_code == 500
    assert response.json() == {
        "detail": {"code": "INTERNAL_ERROR", "message": "Something went wrong on our side"}
    }
    assert "hunter2" not in response.text
