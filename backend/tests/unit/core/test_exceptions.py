from __future__ import annotations

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from src.core.exceptions import AppException
from src.main import register_exception_handlers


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
