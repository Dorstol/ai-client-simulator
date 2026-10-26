from __future__ import annotations

import httpx
import pytest
from src.modules.users.exceptions import GoogleAuthFailed
from src.modules.users.google_client import GoogleClient

PROFILE = {"id": "g1", "email": "a@example.com", "name": "A", "picture": "http://p"}


def _client(handler: httpx.MockTransport) -> GoogleClient:
    return GoogleClient(httpx.AsyncClient(transport=handler))


def _ok_handler(
    token_response: httpx.Response, profile_response: httpx.Response
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return token_response
        return profile_response

    return httpx.MockTransport(handler)


async def test_fetch_profile_success() -> None:
    transport = _ok_handler(
        httpx.Response(200, json={"access_token": "t"}), httpx.Response(200, json=PROFILE)
    )

    profile = await _client(transport).fetch_profile("code")

    assert (profile.id, profile.email, profile.name) == ("g1", "a@example.com", "A")


@pytest.mark.parametrize(
    ("token_response", "profile_response"),
    [
        (httpx.Response(400, json={}), httpx.Response(200, json=PROFILE)),
        (httpx.Response(200, json={"access_token": "t"}), httpx.Response(401, json={})),
        (httpx.Response(200, json={}), httpx.Response(200, json=PROFILE)),
        (
            httpx.Response(200, json={"access_token": "t"}),
            httpx.Response(200, json={"id": "g1"}),
        ),
        (httpx.Response(200, content=b"<html>"), httpx.Response(200, json=PROFILE)),
        (
            httpx.Response(200, json={"access_token": "t"}),
            httpx.Response(200, content=b"not json"),
        ),
    ],
    ids=[
        "token-non-200",
        "profile-non-200",
        "missing-access-token",
        "missing-email",
        "token-non-json",
        "profile-non-json",
    ],
)
async def test_fetch_profile_failures_raise_google_auth_failed(
    token_response: httpx.Response, profile_response: httpx.Response
) -> None:
    with pytest.raises(GoogleAuthFailed):
        await _client(_ok_handler(token_response, profile_response)).fetch_profile("code")


async def test_fetch_profile_transport_error_raises_google_auth_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("boom", request=request)

    with pytest.raises(GoogleAuthFailed):
        await _client(httpx.MockTransport(handler)).fetch_profile("code")
