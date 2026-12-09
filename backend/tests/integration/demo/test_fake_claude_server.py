from __future__ import annotations

import threading
import urllib.error
import urllib.request
from collections.abc import Iterator

import pytest
from anthropic import AsyncAnthropic
from demo.fake_claude import make_server
from src.core.llm import LLMClient
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.models import Message, MessageRole
from src.modules.library.schemas import ChecklistItem
from src.modules.orders.models import OrderStatus
from src.modules.review.review_agent import ReviewAgent
from src.modules.review.review_prompt import build_review_input

from tests.unit.chat.conftest import (
    CHECKLIST,
    GOTCHAS,
    make_library_entry,
    make_transient_order,
)
from tests.unit.review.conftest import check_report


@pytest.fixture(scope="module")
def fake_url() -> Iterator[str]:
    server = make_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def llm_for(url: str) -> LLMClient:
    return LLMClient(AsyncAnthropic(base_url=url, api_key="fake", max_retries=0))


async def test_client_agent_reaches_agreement_through_fake_claude(fake_url: str) -> None:
    history = [
        Message(role=MessageRole.USER, content="Hi! I read the brief."),
        Message(role=MessageRole.CLIENT, content="What would you charge?"),
        Message(role=MessageRole.USER, content="I can do it for $150 in 6 days."),
    ]

    reply = await ClientAgent(llm_for(fake_url)).reply(
        make_transient_order(), make_library_entry(), history
    )

    assert reply.agreed_terms is not None
    assert (reply.agreed_terms.price_cents, reply.agreed_terms.deadline_days) == (15000, 6)


async def test_review_agent_parses_fake_review(fake_url: str) -> None:
    review_input = build_review_input(
        make_transient_order(OrderStatus.DELIVERED),
        list(GOTCHAS),
        [],
        check_report(),
        [ChecklistItem.model_validate(item) for item in CHECKLIST],
        stack_ok=True,
    )

    review = await ReviewAgent(llm_for(fake_url)).review(review_input)

    assert 0 <= review.communication_score <= 100


def status_of(url: str) -> int:
    try:
        with urllib.request.urlopen(url) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return exc.code


def test_health_is_ok(fake_url: str) -> None:
    assert status_of(f"{fake_url}/health") == 200


def test_unknown_path_is_404(fake_url: str) -> None:
    assert status_of(f"{fake_url}/v1/other") == 404
