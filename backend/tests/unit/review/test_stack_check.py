from __future__ import annotations

import asyncio

import httpx
import pytest
from src.modules.review.stack_check import (
    RepoInspector,
    declared_in_library,
    manifest_contradicts,
    normalize_stack_token,
)


@pytest.mark.parametrize(
    ("declared", "expected"),
    [(["vue"], True), (["Vue", "x"], True), (["cobol"], False), ([], False)],
)
def test_declared_stack_must_overlap_library_stacks(declared: list[str], expected: bool) -> None:
    assert declared_in_library(declared, ["vue", "nuxt"]) is expected


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("Vue 3", "vue"),
        ("vue.js", "vue"),
        ("Vue.js 3", "vue"),
        ("VueJS", "vue"),
        ("vue@3.4", "vue"),
        ("React 18.2", "react"),
        ("react.js", "react"),
        ("Next.js 14", "next"),
        ("nuxt v3", "nuxt"),
        ("HTML5", "html"),
        ("  CSS3 ", "css"),
        ("js", "js"),
        ("JavaScript", "javascript"),
        ("ES6", "es"),
        ("3", "3"),
    ],
)
def test_normalize_stack_token_drops_versions_and_js_suffixes(token: str, expected: str) -> None:
    assert normalize_stack_token(token) == expected


@pytest.mark.parametrize(
    ("declared", "library", "expected"),
    [
        (["Vue 3"], ["vue", "nuxt"], True),
        (["Vue.js 3", "Vite"], ["vue"], True),
        (["Nuxt"], ["vue"], True),
        (["vue"], ["nuxt"], True),
        (["Next.js 14"], ["react"], True),
        (["React 18"], ["react", "next"], True),
        (["nuxt"], ["react", "next"], False),
        (["html", "css", "javascript"], ["vue", "nuxt"], False),
        (["HTML5", "CSS3", "JS"], ["html", "css", "javascript"], True),
    ],
)
def test_declared_stack_matches_aliases_and_framework_families(
    declared: list[str], library: list[str], expected: bool
) -> None:
    assert declared_in_library(declared, library) is expected


REACT_ONLY = '{"dependencies": {"react": "^18", "react-dom": "^18"}}'
VITE_ONLY = '{"devDependencies": {"vite": "^5"}}'


def test_undetectable_stacks_never_contradict() -> None:
    assert manifest_contradicts(["html", "css", "js"], VITE_ONLY) is False
    assert manifest_contradicts(["html", "css", "js"], REACT_ONLY) is False


def test_vue_order_with_react_only_repo_contradicts() -> None:
    assert manifest_contradicts(["vue"], REACT_ONLY) is True


def test_vue_order_with_vue_or_nuxt_repo_does_not_contradict() -> None:
    assert manifest_contradicts(["vue"], '{"dependencies": {"Vue": "3"}}') is False
    assert manifest_contradicts(["vue"], '{"dependencies": {"nuxt": "3"}}') is False


def test_repo_without_a_known_framework_does_not_contradict() -> None:
    assert manifest_contradicts(["vue"], VITE_ONLY) is False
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


async def test_inspector_returns_none_for_private_repo() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404)))

    assert await RepoInspector(client).manifest_text("https://github.com/ada/private") is None


async def test_inspector_makes_no_request_for_non_github_or_missing_urls() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, text="vue")

    inspector = RepoInspector(httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    assert await inspector.manifest_text("https://evil.example.com/ada/site") is None
    assert await inspector.manifest_text("https://github.com.evil.example/ada/site") is None
    assert await inspector.manifest_text(None) is None
    assert seen == []


async def test_inspector_has_one_overall_deadline_for_all_manifests() -> None:
    calls = 0

    async def slow(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.2)
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    inspector = RepoInspector(client, deadline_seconds=0.3)

    assert await inspector.manifest_text("https://github.com/ada/site") is None
    assert calls == 2


def test_inspector_default_client_ignores_environment_settings() -> None:
    assert RepoInspector.build_client().trust_env is False


async def test_inspector_treats_network_errors_as_no_information() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = httpx.AsyncClient(transport=httpx.MockTransport(boom))

    assert await RepoInspector(client).manifest_text("https://github.com/ada/site") is None
