from __future__ import annotations

import logging

import httpx
from beartype import beartype

from src.core.config import settings
from src.modules.users.exceptions import GoogleAuthFailed
from src.modules.users.schemas import GoogleProfile

TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"

logger = logging.getLogger(__name__)


@beartype
class GoogleClient:
    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http_client = http_client

    async def fetch_profile(self, code: str) -> GoogleProfile:
        try:
            if self._http_client is not None:
                return await self._fetch(self._http_client, code)
            async with httpx.AsyncClient(timeout=10) as http:
                return await self._fetch(http, code)
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            logger.warning("google profile fetch failed: error=%s", type(exc).__name__)
            raise GoogleAuthFailed() from exc

    async def _fetch(self, http: httpx.AsyncClient, code: str) -> GoogleProfile:
        token_response = await http.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_response.status_code != 200:
            logger.warning("google token exchange rejected: status=%s", token_response.status_code)
            raise GoogleAuthFailed()
        google_token: str = token_response.json()["access_token"]
        profile_response = await http.get(
            USERINFO_URL, headers={"Authorization": f"Bearer {google_token}"}
        )
        if profile_response.status_code != 200:
            logger.warning("google userinfo rejected: status=%s", profile_response.status_code)
            raise GoogleAuthFailed()
        payload = profile_response.json()
        return GoogleProfile(
            id=payload["id"],
            email=payload["email"],
            verified_email=payload.get("verified_email") is True,
            name=payload.get("name") or payload["email"],
            picture=payload.get("picture"),
        )
