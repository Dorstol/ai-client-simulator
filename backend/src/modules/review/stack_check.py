from __future__ import annotations

import logging

import httpx
from beartype import beartype

from src.modules.delivery.exceptions import InvalidRepoUrl
from src.modules.delivery.service import normalize_repo_url

logger = logging.getLogger(__name__)

RAW_BASE = "https://raw.githubusercontent.com"
MANIFESTS = ("package.json", "requirements.txt", "pyproject.toml")
MANIFEST_TIMEOUT_SECONDS = 5.0
MAX_MANIFEST_BYTES = 256 * 1024


@beartype
def declared_in_library(declared_stack: list[str], library_stacks: list[str]) -> bool:
    allowed = {stack.strip().lower() for stack in library_stacks}
    return any(stack.strip().lower() in allowed for stack in declared_stack)


@beartype
def manifest_contradicts(declared_stack: list[str], manifest_text: str | None) -> bool:
    """A manifest contradicts the declaration when it names none of the declared technologies."""
    if manifest_text is None:
        return False
    haystack = manifest_text.lower()
    return not any(stack.strip().lower() in haystack for stack in declared_stack)


@beartype
class RepoInspector:
    """Reads dependency manifests of a public GitHub repo. Any failure means 'no information'."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def manifest_text(self, repo_url: str | None) -> str | None:
        try:
            canonical = normalize_repo_url(repo_url)
        except InvalidRepoUrl:
            return None
        if canonical is None:
            return None
        owner, repo = canonical.removeprefix("https://github.com/").split("/", 1)
        parts: list[str] = []
        client = self._client or httpx.AsyncClient(
            timeout=MANIFEST_TIMEOUT_SECONDS, follow_redirects=False
        )
        try:
            for name in MANIFESTS:
                text = await self._fetch(client, f"{RAW_BASE}/{owner}/{repo}/HEAD/{name}")
                if text is not None:
                    parts.append(text)
        finally:
            if self._client is None:
                await client.aclose()
        return "\n".join(parts) if parts else None

    async def _fetch(self, client: httpx.AsyncClient, url: str) -> str | None:
        try:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    return None
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_MANIFEST_BYTES:
                        return None
        except httpx.HTTPError:
            logger.info("Repository manifest could not be fetched url=%s", url)
            return None
        return body.decode(errors="replace")
