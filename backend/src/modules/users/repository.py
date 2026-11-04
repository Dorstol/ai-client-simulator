from __future__ import annotations

import uuid
from datetime import datetime

from beartype import beartype
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.users.models import User, UserToken


@beartype
class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_by_email(
        self, email: str, name: str, picture: str | None, google_id: str
    ) -> User:
        """Insert, or refresh name and picture of the row with this email; an existing row keeps
        its google_id."""
        statement = (
            insert(User)
            .values(email=email, name=name, picture=picture, google_id=google_id)
            .on_conflict_do_update(
                index_elements=[User.email],
                set_={"name": name, "picture": picture, "updated_at": func.now()},
            )
            .returning(User)
            .execution_options(populate_existing=True)
        )
        user = (await self.session.scalars(statement)).one()
        await self.session.flush()
        return user

    async def create(self, email: str, name: str, picture: str | None, google_id: str) -> User:
        user = User(email=email, name=name, picture=picture, google_id=google_id)
        self.session.add(user)
        await self.session.flush()
        return user

    async def update_profile(
        self, user_id: uuid.UUID, *, email: str, name: str, picture: str | None
    ) -> User:
        statement = (
            update(User)
            .where(User.id == user_id)
            .values(email=email, name=name, picture=picture, updated_at=func.now())
            .returning(User)
            .execution_options(populate_existing=True)
        )
        user = (await self.session.scalars(statement)).one()
        await self.session.flush()
        return user

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self.session.get(User, user_id)

    async def set_locale(self, user_id: uuid.UUID, locale: str) -> User:
        statement = (
            update(User)
            .where(User.id == user_id)
            .values(locale=locale, updated_at=func.now())
            .returning(User)
            .execution_options(populate_existing=True)
        )
        user = (await self.session.scalars(statement)).one()
        await self.session.flush()
        return user

    async def get_by_google_id(self, google_id: str) -> User | None:
        return await self.session.scalar(select(User).where(User.google_id == google_id))

    async def get_by_email(self, email: str) -> User | None:
        return await self.session.scalar(select(User).where(User.email == email))


@beartype
class UserTokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        user_id: uuid.UUID,
        access_token: str,
        expires_at: datetime,
        refresh_token: str,
        refresh_token_expires_at: datetime,
    ) -> UserToken:
        token = UserToken(
            user_id=user_id,
            access_token=access_token,
            expires_at=expires_at,
            refresh_token=refresh_token,
            refresh_token_expires_at=refresh_token_expires_at,
        )
        self.session.add(token)
        await self.session.flush()
        return token

    async def get_by_refresh_token(self, refresh_token: str) -> UserToken | None:
        return await self.session.scalar(
            select(UserToken).where(UserToken.refresh_token == refresh_token)
        )

    async def get_by_access_token(self, access_token: str) -> UserToken | None:
        return await self.session.scalar(
            select(UserToken).where(UserToken.access_token == access_token)
        )

    async def rotate_if_current(
        self,
        old_refresh_token: str,
        access_token: str,
        expires_at: datetime,
        refresh_token: str,
        refresh_token_expires_at: datetime,
    ) -> UserToken | None:
        statement = (
            update(UserToken)
            .where(UserToken.refresh_token == old_refresh_token)
            .values(
                access_token=access_token,
                expires_at=expires_at,
                refresh_token=refresh_token,
                refresh_token_expires_at=refresh_token_expires_at,
            )
            .returning(UserToken)
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(statement)).one_or_none()

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        await self.session.execute(delete(UserToken).where(UserToken.user_id == user_id))
        await self.session.flush()
