from __future__ import annotations

import httpx
import pytest
from src.modules.review.stack_check import (
    RepoInspector,
    declared_in_library,
    manifest_contradicts,
)


@pytest.mark.parametrize(
    ("declared", "expected"),
    [(["vue"], True), (["Vue", "x"], True), (["cobol"], False), ([], False)],
)
def test_declared_stack_must_overlap_library_stacks(declared: list[str], expected: bool) -> None:
    assert declared_in_library(declared, ["vue", "nuxt"]) is expected


def test_manifest_contradicts_only_when_it_names_no_declared_stack() -> None:
    assert manifest_contradicts(["vue"], '{"dependencies": {"react": "1"}}') is True
    assert manifest_contradicts(["vue"], '{"dependencies": {"Vue": "1"}}') is False
    assert manifest_contradicts(["vue"], None) is False


async def test_inspector_reads_manifests_from_raw_github() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path.endswith("package.json"):
            return httpx.Response(200, text='{"dependencies": {"vue": "3"}}')
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    text = await RepoInspector(client).manifest_text("https://github.com/ada/site.git")

    assert text is not None and "vue" in text
    assert seen[0] == "https://raw.githubusercontent.com/ada/site/HEAD/package.json"


async def test_inspector_returns_none_for_private_or_non_github_repos() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    inspector = RepoInspector(client)

    assert await inspector.manifest_text("https://github.com/ada/private") is None
    assert await inspector.manifest_text("https://evil.example.com/ada/site") is None
    assert await inspector.manifest_text(None) is None


async def test_inspector_treats_network_errors_as_no_information() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = httpx.AsyncClient(transport=httpx.MockTransport(boom))

    assert await RepoInspector(client).manifest_text("https://github.com/ada/site") is None
