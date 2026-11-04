from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from src.core.config import settings
from src.core.jobs.models import Job
from src.modules.library.models import Persona
from src.modules.orders.exceptions import InvalidOrderTransition, TermsNotAgreed
from src.modules.orders.models import Order, OrderStatus
from src.modules.orders.service import OrderService

from tests.unit.orders.conftest import NOW, MakeLibraryOrder


async def jobs_of(db_session: AsyncSession, job_type: str) -> list[Job]:
    statement = select(Job).where(Job.type == job_type).order_by(Job.run_at)
    return list((await db_session.scalars(statement)).all())


async def agreed_order(
    order_service: OrderService,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
    *,
    days: int = 4,
    persona: Persona = Persona.POLITE,
    slug: str = "landing",
) -> Order:
    entry = await make_library_order(
        slug,
        persona=persona,
        change_request="Please add a gallery page"
        if persona is Persona.CHANGES_REQUIREMENTS
        else None,
    )
    order = await order_service.apply(user_id, entry.id, now=NOW)
    await order_service.transition(order.id, OrderStatus.NEGOTIATING)
    return await order_service.record_terms(
        order.id, user_id, price_cents=9000, deadline_days=days, scope="Landing page"
    )


async def test_apply_enqueues_first_patience_job(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    entry = await make_library_order()

    order = await order_service.apply(user_id, entry.id, now=NOW)

    [job] = await jobs_of(db_session, "client_patience")
    assert job.run_at == NOW + timedelta(hours=settings.client_patience_hours)
    assert job.dedupe_key == f"patience:{order.id}:0"
    assert job.input_data == {"order_id": str(order.id)}


@pytest.mark.parametrize("status", [OrderStatus.APPLIED, OrderStatus.NEGOTIATING])
async def test_confirm_requires_agreed_terms(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
    status: OrderStatus,
) -> None:
    entry = await make_library_order()
    order = await order_service.apply(user_id, entry.id, now=NOW)
    if status == OrderStatus.NEGOTIATING:
        await order_service.transition(order.id, OrderStatus.NEGOTIATING)

    with pytest.raises(TermsNotAgreed):
        await order_service.confirm_agreement(order.id, user_id, now=NOW)

    assert await jobs_of(db_session, "order_expire") == []


async def test_confirm_sets_deadline_from_agreed_days(
    order_service: OrderService, user_id: uuid.UUID, make_library_order: MakeLibraryOrder
) -> None:
    order = await agreed_order(order_service, user_id, make_library_order, days=4)

    confirmed = await order_service.confirm_agreement(order.id, user_id, now=NOW)

    assert confirmed.status == OrderStatus.IN_PROGRESS
    assert confirmed.deadline_at == NOW + timedelta(days=4)


async def test_confirm_enqueues_all_lifecycle_jobs_with_dedupe_keys(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    order = await agreed_order(
        order_service, user_id, make_library_order, days=4, persona=Persona.CHANGES_REQUIREMENTS
    )
    deadline = NOW + timedelta(days=4)

    await order_service.confirm_agreement(order.id, user_id, now=NOW)

    expected = {
        "deadline_reminder": deadline - timedelta(hours=24),
        "client_check_in": NOW + timedelta(days=2),
        "requirements_change": NOW + timedelta(days=4) * 0.4,
        "order_expire": deadline + timedelta(hours=settings.late_grace_hours),
    }
    for job_type, run_at in expected.items():
        [job] = await jobs_of(db_session, job_type)
        assert job.run_at == run_at, job_type
        assert job.dedupe_key == f"{job_type}:{order.id}"
        assert job.input_data == {"order_id": str(order.id)}


async def test_no_reminder_for_a_deadline_within_a_day(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    # A "deadline in 24 hours" email right after confirming says nothing new; the client's
    # mid-way check-in still comes.
    order = await agreed_order(order_service, user_id, make_library_order, days=1)

    await order_service.confirm_agreement(order.id, user_id, now=NOW)

    assert await jobs_of(db_session, "deadline_reminder") == []
    [check_in] = await jobs_of(db_session, "client_check_in")
    assert check_in.run_at == NOW + timedelta(hours=12)


async def test_reminder_runs_a_day_before_a_two_day_deadline(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    order = await agreed_order(order_service, user_id, make_library_order, days=2)

    await order_service.confirm_agreement(order.id, user_id, now=NOW)

    [reminder] = await jobs_of(db_session, "deadline_reminder")
    assert reminder.run_at == NOW + timedelta(hours=24)


async def test_requirements_change_job_only_for_changing_persona(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    order = await agreed_order(order_service, user_id, make_library_order)

    await order_service.confirm_agreement(order.id, user_id, now=NOW)

    assert await jobs_of(db_session, "requirements_change") == []
    assert len(await jobs_of(db_session, "client_check_in")) == 1


async def test_double_confirm_raises_and_enqueues_nothing_more(
    order_service: OrderService,
    db_session: AsyncSession,
    user_id: uuid.UUID,
    make_library_order: MakeLibraryOrder,
) -> None:
    order = await agreed_order(order_service, user_id, make_library_order)
    await order_service.confirm_agreement(order.id, user_id, now=NOW)
    before = len((await db_session.scalars(select(Job))).all())

    with pytest.raises(InvalidOrderTransition):
        await order_service.confirm_agreement(order.id, user_id, now=NOW + timedelta(hours=1))

    assert len((await db_session.scalars(select(Job))).all()) == before
    refreshed = await order_service.get(order.id, user_id)
    assert refreshed.deadline_at == NOW + timedelta(days=4)
