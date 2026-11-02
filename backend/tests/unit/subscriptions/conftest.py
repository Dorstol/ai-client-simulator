# pyright: reportUnusedImport=false
# ruff: noqa: F811
from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.modules.subscriptions.repository import SubscriptionRepository

from tests.unit.orders.conftest import (  # noqa: F401
    NOW,
    MakeLibraryOrder,
    MakeUser,
    job_service,
    library_service,
    make_library_order,
    make_user,
    order_repo,
    order_service,
    profile_service,
    quota_service,
    user_id,
)


@pytest.fixture
def subscription_repo(db_session: AsyncSession) -> SubscriptionRepository:
    return SubscriptionRepository(db_session)


@pytest.fixture(autouse=True)
def roomy_parallel_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    # The monthly quota must be the limit under test, not the parallel-order cap.
    monkeypatch.setattr(settings, "max_parallel_orders", 50)
