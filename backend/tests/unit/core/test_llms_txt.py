from __future__ import annotations

from httpx import ASGITransport, AsyncClient
from src.main import app


async def test_llms_txt_lists_every_registered_path() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/llms.txt")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    for path in app.openapi()["paths"]:
        assert path in response.text
