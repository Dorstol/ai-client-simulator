from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address

from src.core.schemas import BaseSchema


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
