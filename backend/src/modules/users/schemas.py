from __future__ import annotations

import uuid

from pydantic import BaseModel

from src.core.schemas import BaseSchema


class GoogleProfile(BaseModel):
    id: str
    email: str
    verified_email: bool = False
    name: str
    picture: str | None = None


class GoogleCodeRequest(BaseSchema):
    code: str


class RefreshRequest(BaseSchema):
    refresh_token: str


class GoogleLoginResponse(BaseSchema):
    url: str


class TokenPair(BaseSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserResponse(BaseSchema):
    id: uuid.UUID
    email: str
    name: str
    picture: str | None
    locale: str
