from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from src.modules.users.models import User
from src.modules.users.repository import UserRepository, UserTokenRepository


async def test_upsert_by_email_inserts_new_user(user_repo: UserRepository) -> None:
    user = await user_repo.upsert_by_email("a@example.com", "A", "pic", "g-1")

    assert user.id is not None
    assert user.email == "a@example.com"
    assert user.locale == "en"


async def test_upsert_by_email_updates_existing_row(
    user_repo: UserRepository, db_session: AsyncSession
) -> None:
    first = await user_repo.upsert_by_email("a@example.com", "A", "pic", "g-1")
    second = await user_repo.upsert_by_email("a@example.com", "A2", "pic2", "g-1")

    count = await db_session.scalar(select(func.count()).select_from(User))
    assert count == 1
    assert second.id == first.id
    assert (second.name, second.picture) == ("A2", "pic2")


async def test_token_repo_creates_and_finds_by_refresh_token(
    user_repo: UserRepository, token_repo: UserTokenRepository
) -> None:
    user = await user_repo.upsert_by_email("a@example.com", "A", None, "g-1")
    now = datetime.now(UTC)

    await token_repo.create(
        user.id, "acc", now + timedelta(hours=1), "ref", now + timedelta(days=1)
    )

    found = await token_repo.get_by_refresh_token("ref")
    assert found is not None and found.user_id == user.id
    assert await token_repo.get_by_refresh_token("nope") is None


async def test_token_repo_delete_for_user_removes_all(
    user_repo: UserRepository, token_repo: UserTokenRepository
) -> None:
    user = await user_repo.upsert_by_email("a@example.com", "A", None, "g-1")
    now = datetime.now(UTC)
    await token_repo.create(user.id, "acc1", now, "ref1", now)
    await token_repo.create(user.id, "acc2", now, "ref2", now)

    await token_repo.delete_for_user(user.id)

    assert await token_repo.get_by_refresh_token("ref1") is None
    assert await token_repo.get_by_access_token("acc2") is None


async def test_rotate_if_current_succeeds_once_then_returns_none(
    user_repo: UserRepository, token_repo: UserTokenRepository
) -> None:
    user = await user_repo.upsert_by_email("a@example.com", "A", None, "g-1")
    now = datetime.now(UTC)
    await token_repo.create(user.id, "acc", now, "ref", now)

    first = await token_repo.rotate_if_current("ref", "acc2", now, "ref2", now)
    second = await token_repo.rotate_if_current("ref", "acc3", now, "ref3", now)

    assert first is not None and first.refresh_token == "ref2"
    assert second is None
    assert await token_repo.get_by_access_token("acc3") is None


async def test_upsert_by_email_refreshes_updated_at_on_conflict(
    user_repo: UserRepository, db_session: AsyncSession
) -> None:
    first = await user_repo.upsert_by_email("a@example.com", "A", "pic", "g-1")
    past = datetime(2000, 1, 1, tzinfo=UTC)
    await db_session.execute(update(User).where(User.id == first.id).values(updated_at=past))

    second = await user_repo.upsert_by_email("a@example.com", "A2", "pic", "g-1")

    assert second.updated_at > past


async def test_create_and_find_by_google_id_and_email(user_repo: UserRepository) -> None:
    user = await user_repo.create("a@example.com", "A", None, "g-1")

    assert await user_repo.get_by_google_id("g-1") == user
    assert await user_repo.get_by_email("a@example.com") == user
    assert await user_repo.get_by_google_id("g-2") is None
    assert await user_repo.get_by_email("b@example.com") is None


async def test_upsert_by_email_never_repoints_the_google_id(user_repo: UserRepository) -> None:
    first = await user_repo.upsert_by_email("a@example.com", "A", None, "g-1")

    second = await user_repo.upsert_by_email("a@example.com", "A2", None, "g-other")

    assert second.id == first.id
    assert second.google_id == "g-1"


async def test_update_profile_changes_email_name_and_picture(user_repo: UserRepository) -> None:
    user = await user_repo.create("a@example.com", "A", None, "g-1")

    updated = await user_repo.update_profile(
        user.id, email="new@example.com", name="A2", picture="p"
    )

    assert (updated.email, updated.name, updated.picture) == ("new@example.com", "A2", "p")
