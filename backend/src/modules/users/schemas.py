from __future__ import annotations

import uuid

from pydantic import BaseModel, Field

from src.core.schemas import BaseSchema


class GoogleProfile(BaseModel):
    id: str
    email: str
    verified_email: bool = False
    name: str
    picture: str | None = None


class GoogleCodeRequest(BaseSchema):
    code: str = Field(min_length=1, max_length=2048)


class RefreshRequest(BaseSchema):
    refresh_token: str = Field(max_length=4096)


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
