from __future__ import annotations

import httpx
from beartype import beartype

from src.core.config import settings
from src.modules.users.exceptions import GoogleAuthFailed
from src.modules.users.schemas import GoogleProfile

TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"


@beartype
class GoogleClient:
    async def fetch_profile(self, code: str) -> GoogleProfile:
        async with httpx.AsyncClient(timeout=10) as http:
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
                raise GoogleAuthFailed()
            google_token: str = token_response.json()["access_token"]
            profile_response = await http.get(
                USERINFO_URL, headers={"Authorization": f"Bearer {google_token}"}
            )
            if profile_response.status_code != 200:
                raise GoogleAuthFailed()
            payload = profile_response.json()
        return GoogleProfile(
            id=payload["id"],
            email=payload["email"],
            name=payload.get("name") or payload["email"],
            picture=payload.get("picture"),
        )
