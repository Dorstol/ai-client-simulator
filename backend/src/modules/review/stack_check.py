from __future__ import annotations

import asyncio
import logging
import re

import httpx
from beartype import beartype

from src.modules.delivery.exceptions import InvalidRepoUrl
from src.modules.delivery.service import normalize_repo_url

logger = logging.getLogger(__name__)

RAW_BASE = "https://raw.githubusercontent.com"
MANIFESTS = ("package.json", "requirements.txt", "pyproject.toml")
MANIFEST_TIMEOUT_SECONDS = 5.0
MAX_MANIFEST_BYTES = 256 * 1024
# Dependency names that identify a stack in a manifest; stacks absent here cannot be detected.
DETECTABLE_STACKS: dict[str, tuple[str, ...]] = {
    "vue": ("vue",),
    "nuxt": ("nuxt",),
    "react": ("react",),
    "next": ("next",),
    "svelte": ("svelte",),
    "angular": ("@angular/core",),
    "solid": ("solid-js",),
    "astro": ("astro",),
    "django": ("django",),
    "flask": ("flask",),
    "fastapi": ("fastapi",),
}


# A framework and its meta-framework share one dependency tree, so either satisfies the other.
FAMILIES: tuple[frozenset[str], ...] = (frozenset({"vue", "nuxt"}), frozenset({"react", "next"}))
VERSION_SUFFIX = re.compile(r"[\s@-]*v?\d+(?:\.\d+)*$")
JS_SUFFIX = re.compile(r"\.?js$")


@beartype
def normalize_stack_token(token: str) -> str:
    """'Vue.js 3' -> 'vue', 'HTML5' -> 'html'; a token that would become empty is kept."""
    name = token.strip().lower()
    for pattern in (VERSION_SUFFIX, JS_SUFFIX, VERSION_SUFFIX):
        stripped = pattern.sub("", name).strip()
        if stripped:
            name = stripped
    return name


def _with_families(stacks: set[str]) -> set[str]:
    expanded = set(stacks)
    for family in FAMILIES:
        if expanded & family:
            expanded |= family
    return expanded


@beartype
def declared_in_library(declared_stack: list[str], library_stacks: list[str]) -> bool:
    allowed = _with_families({normalize_stack_token(stack) for stack in library_stacks})
    return any(normalize_stack_token(stack) in allowed for stack in declared_stack)


def _names(token: str, text: str) -> bool:
    return re.search(rf"(?<![\w@/.-]){re.escape(token)}(?![\w.-])", text) is not None


@beartype
def manifest_contradicts(required_stacks: list[str], manifest_text: str | None) -> bool:
    """True only on positive evidence: the manifest names a known framework that the order does
    not allow and names none of the allowed detectable ones. Stacks without a dependency
    signature (html, css, js) are never grounds for a mismatch."""
    if manifest_text is None:
        return False
    required = _with_families({stack.strip().lower() for stack in required_stacks})
    haystack = manifest_text.lower()
    required_signatures = {
        token for stack in required for token in DETECTABLE_STACKS.get(stack, ())
    }
    if not required_signatures:
        return False
    if any(_names(token, haystack) for token in required_signatures):
        return False
    return any(
        _names(token, haystack)
        for stack, tokens in DETECTABLE_STACKS.items()
        if stack not in required
        for token in tokens
    )


@beartype
class RepoInspector:
    """Reads dependency manifests of a public GitHub repo. Any failure means 'no information'."""

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        deadline_seconds: float = MANIFEST_TIMEOUT_SECONDS,
    ) -> None:
        self._client = client
        self._deadline_seconds = deadline_seconds

    @staticmethod
    def build_client() -> httpx.AsyncClient:
        # trust_env=False: proxy and CA settings from the environment must not redirect this.
        return httpx.AsyncClient(
            timeout=MANIFEST_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False
        )

    async def manifest_text(self, repo_url: str | None) -> str | None:
        try:
            canonical = normalize_repo_url(repo_url)
        except InvalidRepoUrl:
            return None
        if canonical is None:
            return None
        owner, repo = canonical.removeprefix("https://github.com/").split("/", 1)
        client = self._client or self.build_client()
        parts: list[str] = []
        try:
            # One deadline for all manifests, so a slow host cannot stall the job three times.
            async with asyncio.timeout(self._deadline_seconds):
                for name in MANIFESTS:
                    text = await self._fetch(client, f"{RAW_BASE}/{owner}/{repo}/HEAD/{name}")
                    if text is not None:
                        parts.append(text)
        except TimeoutError:
            logger.info("Repository manifests timed out owner=%s repo=%s", owner, repo)
            return None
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
