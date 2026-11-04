from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from playwright.async_api import Browser, Playwright
from playwright.async_api import Error as PlaywrightError
from src.modules.delivery import auto_checker
from src.modules.delivery.auto_checker import AutoChecker
from src.modules.delivery.exceptions import BrowserUnavailable
from src.modules.library.schemas import ChecklistItem, ChecklistKind

URL = "https://site.example/"
PROXY_URL = "http://127.0.0.1:41234"
ITEMS = [
    ChecklistItem(id="loads", description="loads", kind=ChecklistKind.AUTO, scenario="page_loads")
]


def fake_playwright(launch: AsyncMock) -> MagicMock:
    playwright = MagicMock(spec=Playwright)
    playwright.chromium.executable_path = "/fake/chromium"
    playwright.chromium.launch = launch
    return playwright


def patch_playwright(monkeypatch: pytest.MonkeyPatch, playwright: MagicMock) -> None:
    @asynccontextmanager
    async def started() -> AsyncGenerator[MagicMock]:
        yield playwright

    monkeypatch.setattr(auto_checker, "async_playwright", started)


async def test_chromium_that_cannot_launch_is_an_unavailable_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launch = AsyncMock(side_effect=PlaywrightError("Executable doesn't exist"))
    patch_playwright(monkeypatch, fake_playwright(launch))

    with pytest.raises(BrowserUnavailable):
        await AutoChecker(lighthouse=None).run(URL, ITEMS, PROXY_URL)


async def test_playwright_that_cannot_start_is_an_unavailable_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @asynccontextmanager
    async def broken() -> AsyncGenerator[MagicMock]:
        raise FileNotFoundError("playwright driver")
        yield MagicMock()

    monkeypatch.setattr(auto_checker, "async_playwright", broken)

    with pytest.raises(BrowserUnavailable):
        await AutoChecker(lighthouse=None).run(URL, ITEMS, PROXY_URL)


async def test_self_check_launches_and_closes_chromium_without_a_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = MagicMock(spec=Browser)
    browser.close = AsyncMock()
    launch = AsyncMock(return_value=browser)
    patch_playwright(monkeypatch, fake_playwright(launch))

    await AutoChecker(lighthouse=None, chromium_sandbox=False).self_check()

    launch.assert_awaited_once()
    assert launch.await_args is not None
    assert launch.await_args.kwargs["chromium_sandbox"] is False
    assert not any(arg.startswith("--proxy-server") for arg in launch.await_args.kwargs["args"])
    browser.close.assert_awaited_once()


async def test_self_check_raises_when_chromium_cannot_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launch = AsyncMock(side_effect=PlaywrightError("No usable sandbox!"))
    patch_playwright(monkeypatch, fake_playwright(launch))

    with pytest.raises(BrowserUnavailable):
        await AutoChecker(lighthouse=None).self_check()
