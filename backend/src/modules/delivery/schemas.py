from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address

from pydantic import Field, field_validator

from src.core.schemas import BaseSchema, CleanStr
from src.core.text import without_nul
from src.modules.library.schemas import ChecklistItem

EVIDENCE_LIMIT = 300


class DeliveryCreate(BaseSchema):
    url: str = Field(max_length=2048)
    declared_stack: CleanStr = Field(max_length=200)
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


class CheckResult(BaseSchema):
    id: str
    passed: bool
    evidence: str

    @field_validator("evidence", mode="before")
    @classmethod
    def _truncate_evidence(cls, value: object) -> str:
        return without_nul(str(value))[:EVIDENCE_LIMIT]


class LighthouseScores(BaseSchema):
    performance: int | None = Field(default=None, ge=0, le=100)
    accessibility: int | None = Field(default=None, ge=0, le=100)
    best_practices: int | None = Field(default=None, ge=0, le=100)
    seo: int | None = Field(default=None, ge=0, le=100)


class AutoCheckReport(BaseSchema):
    reachable: bool
    items: list[CheckResult]
    lighthouse: LighthouseScores | None


class CheckerRequest(BaseSchema):
    """What CheckerRunner sends to the checker child on stdin."""

    url: str = Field(max_length=2048)
    proxy_url: str = Field(max_length=64)
    items: list[ChecklistItem]
    budget_seconds: float = Field(gt=0)
    step_seconds: float = Field(gt=0)
    deadline_seconds: float = Field(gt=0)
    chromium_sandbox: bool
    memory_limit_mb: int = Field(gt=0)
    lighthouse: bool
