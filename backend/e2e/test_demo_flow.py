"""One order from the login page to the client's review, through the running demo stack."""

from __future__ import annotations

import os
import re

from playwright.sync_api import Page, expect, sync_playwright

BASE_URL = os.environ.get("E2E_BASE_URL", "http://localhost:3000").rstrip("/")
OFFER = "I can build it for $500 in 5 days."
AGREEMENT_TIMEOUT_MS = 60_000
REVIEW_TIMEOUT_MS = 180_000


def take_an_order(page: Page) -> None:
    page.goto(f"{BASE_URL}/en/login")
    page.get_by_role("button", name="Try the demo").click()
    page.wait_for_url(re.compile(r"/en/feed"))

    page.get_by_role("article").first.get_by_role("button").first.click()
    page.get_by_role("dialog").get_by_role("button", name="Apply").click()
    page.wait_for_url(re.compile(r"/en/orders/"))


def agree_on_terms(page: Page) -> None:
    page.get_by_role("textbox", name=re.compile(r"^Message to")).fill(OFFER)
    page.get_by_role("button", name="Send", exact=True).click()

    confirm = page.get_by_role("button", name="Confirm and start the clock")
    expect(confirm).to_be_visible(timeout=AGREEMENT_TIMEOUT_MS)
    confirm.click()


def deliver(page: Page) -> None:
    page.get_by_label("Site URL").fill("https://example.com")
    page.get_by_label("Stack you used").fill("html, css")
    page.get_by_role("button", name="Deliver", exact=True).click()


def test_demo_order_from_login_to_review() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_default_timeout(20_000)
        try:
            take_an_order(page)
            agree_on_terms(page)
            deliver(page)

            expect(page.get_by_text("Score", exact=True)).to_be_visible(timeout=REVIEW_TIMEOUT_MS)
            expect(page.locator(".result__total")).to_have_text(re.compile(r"^\s*\d+ of \d+\s*$"))
        finally:
            browser.close()
