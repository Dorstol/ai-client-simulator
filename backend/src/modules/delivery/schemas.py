from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address

from pydantic import Field

from src.core.schemas import BaseSchema


class DeliveryCreate(BaseSchema):
    url: str = Field(max_length=2048)
    declared_stack: str = Field(max_length=200)
    repo_url: str | None = Field(default=None, max_length=2048)


class SafeUrl(BaseSchema):
    url: str
    scheme: str
    host: str
    port: int
    ips: list[IPv4Address | IPv6Address]


class FetchResult(BaseSchema):
    status: int
    final_url: str
    content_type: str
    body_bytes: bytes
