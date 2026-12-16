from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Literal, overload

from sqlalchemy import (
    ColumnElement,
    Row,
    UnaryExpression,
    and_,
    delete,
    insert,
    select,
    update,
)

from resource_server.datastructures.exceptions import (
    ResourceDeletedError,
    UniquenessViolationError,
)
from resource_server.datastructures.requests import SortOption
from resource_server.models.data_transport.forum import (
    ForumAdminResult,
    ForumAdminUserResult,
    ForumResult,
)
from resource_server.models.database import (
    AdminRoles,
    Forum,
    ForumAdmin,
    ForumSubscription,
    User,
)
from resource_server.repositories.domain import AbstractResourceWorkRepository
from resource_server.repositories.user import UserResult
from resource_server.utils.helpers import normalize_optional_datetime


@dataclass(slots=True)
class ForumRepository(AbstractResourceWorkRepository):
    async def get_forum(self, forum_id: int) -> ForumResult | None:
        async with self._work_scoped_session() as session:
            forum: Forum | None = (
                await session.execute(select(Forum).where(Forum.id_ == forum_id))
            ).scalar_one_or_none()

            if not forum:
                return None

            return ForumResult.construct_from_orm(forum)

    async def get_forum_by_name(self, name: str) -> ForumResult | None:
        async with self._work_scoped_session() as session:
            forum: Forum | None = (
                await session.execute(select(Forum).where(Forum.name_ == name))
            ).scalar_one_or_none()

            if not forum:
                return None

            return ForumResult.construct_from_orm(forum)

    async def get_forums(
        self,
        cursor: int = 0,
        search_param: str | None = None,
        parent_anime_id: int | None = None,
    ) -> list[ForumResult]:
        where_clauses: list[ColumnElement] = [Forum.id_ > cursor]
        if search_param:
            where_clauses.append(Forum.name_.ilike(f"%{search_param}%"))
        if parent_anime_id:
            where_clauses.append(Forum.anime == parent_anime_id)

        async with self._work_scoped_session() as session:
            forums: list[Forum] = list(
                (await session.execute(select(Forum).where(and_(*where_clauses))))
                .scalars()
                .all()
            )

            return [ForumResult.construct_from_orm(f) for f in forums]

    async def create_forum(
        self,
        name: str,
        description: str,
        parent_anime_id: int,
        creator_id: int,
        creation_time: datetime | None = None,
    ) -> ForumResult:
        async with self._work_scoped_session() as session:
            forum: Forum = (
                await session.execute(
                    insert(Forum)
                    .values(
                        name_=name,
                        desscription=description,
                        anime=parent_anime_id,
                        created_at=creation_time,
                    )
                    .returning(Forum)
                )
            ).scalar_one()

            await session.flush()
            await session.execute(
                insert(ForumAdmin).values(
                    forum_id=forum.id_, user_id=creator_id, role=AdminRoles.OWNER
                )
            )

            return ForumResult.construct_from_orm(forum)

    async def get_forum_owner(self, forum_id: int) -> UserResult:
        async with self._work_scoped_session() as session:
            user: User = (
                await session.execute(
                    select(User)
                    .join(ForumAdmin, ForumAdmin.forum_id == Forum.id_)
                    .join(User, User.id_ == ForumAdmin.user_id)
                    .where(
                        (Forum.id_ == forum_id)
                        & (ForumAdmin.role == AdminRoles.OWNER.value)
                    )
                )
            ).scalar_one()

            return UserResult.construct_from_orm(user)

    async def get_forum_admin(
        self, forum_id: int, user_id: int
    ) -> ForumAdminResult | None:
        async with self._work_scoped_session() as session:
            admin: ForumAdmin | None = (
                await session.execute(
                    select(ForumAdmin).where(
                        (ForumAdmin.forum_id == forum_id)
                        & (ForumAdmin.user_id == user_id)
                    )
                )
            ).scalar_one_or_none()

            if not admin:
                return None

            return ForumAdminResult.construct_from_orm(admin)

    @overload
    async def update_forum(
        self,
        forum_id: int,
        title: str | None,
        description: str | None,
        *,
        return_forum: Literal[False],
    ) -> None: ...

    @overload
    async def update_forum(
        self,
        forum_id: int,
        title: str | None,
        description: str | None,
        *,
        return_forum: Literal[True],
    ) -> ForumResult: ...

    @overload
    async def update_forum(
        self,
        forum_id: int,
        title: str | None,
        description: str | None,
    ) -> None: ...

    async def update_forum(
        self,
        forum_id: int,
        title: str | None,
        description: str | None,
        *,
        return_forum: bool = False,
    ) -> ForumResult | None:
        if not (title or description):
            raise ValueError("Empty updation requested")
        update_clauses: dict[str, str] = {}
        if title:
            update_clauses["title"] = title
        if description:
            update_clauses["description"] = description

        async with self._work_scoped_session() as session:
            forum: Forum = (
                await session.execute(
                    update(Forum)
                    .where(Forum.id_ == forum_id)
                    .values(**update_clauses)
                    .returning(Forum)
                )
            ).scalar_one()

            if return_forum:
                return ForumResult.construct_from_orm(forum)

    async def add_forum_admin(
        self,
        forum_id: int,
        user_id: int,
        role: Literal[AdminRoles.SUPER, AdminRoles.ADMIN],
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                insert(ForumAdmin).values(
                    forum_id=forum_id, user_id=user_id, role=role.value
                )
            )

    async def remove_forum_admin(self, forum_id: int, admin_id: int) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                delete(ForumAdmin).where(
                    (ForumAdmin.forum_id == forum_id) & (ForumAdmin.user_id == admin_id)
                )
            )

    async def get_forum_admin_users(
        self, forum_id: int, cursor: int = 0, limit: int | None = None
    ) -> list[ForumAdminUserResult]:
        async with self._work_scoped_session() as session:
            forum_admin_users: list[Row[tuple[User, str]]] = list(
                (
                    await session.execute(
                        select(User, ForumAdmin.role)
                        .join(ForumAdmin, ForumAdmin.user_id == User.id_)
                        .where((ForumAdmin.forum_id == forum_id) & (User.id_ > cursor))
                        .limit(limit)
                    )
                ).all()
            )

            return [
                ForumAdminUserResult.construct_from_orm(*i) for i in forum_admin_users
            ]

    async def update_admin_role(
        self, forum_id: int, admin_id: int, role: AdminRoles
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                update(ForumAdmin)
                .where(
                    (ForumAdmin.forum_id == forum_id) & (ForumAdmin.user_id == admin_id)
                )
                .values(role=role)
            )

    async def check_subscription(self, forum_id: int, user_id: int) -> bool:
        async with self._work_scoped_session() as session:
            subscription: ForumSubscription | None = (
                await session.execute(
                    select(ForumSubscription).where(
                        (ForumSubscription.user_id == user_id)
                        & (ForumSubscription.forum_id == forum_id)
                    )
                )
            ).scalar_one_or_none()

            return bool(subscription)

    async def get_user_forums(
        self,
        user_id: int,
        limit: int,
        cursor: int = 0,
        sort_option: SortOption = SortOption.DESCENDING,
    ) -> list[ForumResult]:
        order_clause: Callable[[], UnaryExpression] = (
            ForumSubscription.time_subscribed.desc
        )
        if sort_option == SortOption.ASCENDING:
            order_clause = ForumSubscription.time_subscribed.asc

        async with self._work_scoped_session() as session:
            forums: list[Forum] = list(
                (
                    await session.execute(
                        select(Forum)
                        .select_from(ForumSubscription)
                        .join(Forum, Forum.id_ == ForumSubscription.forum_id)
                        .where(
                            (ForumSubscription.user_id == user_id)
                            & (ForumSubscription.forum_id > cursor)
                        )
                        .order_by(order_clause)
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )

            return [ForumResult.construct_from_orm(forum) for forum in forums]

    async def soft_delete_forum(
        self,
        forum_id: int,
        deletion_time: datetime | None = None,
        raise_on_misisng: bool = True,
    ) -> None:
        async with self._work_scoped_session() as session:
            result = (
                await session.execute(
                    update(Forum)
                    .where(Forum.id_ == forum_id, Forum.time_deleted.is_(None))
                    .values(deleted=True, time_deleted=deletion_time)
                    .returning(Forum.id_)
                )
            ).scalar_one_or_none()
        if result is None and raise_on_misisng:
            raise UniquenessViolationError("Forum already deleted")

    async def subscribe_to_forum(
        self, forum_id: int, user_id: int, time_subscribed: datetime | None = None
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                insert(ForumSubscription).values(
                    user_id=user_id,
                    forum_id=forum_id,
                    time_subscribed=normalize_optional_datetime(time_subscribed),
                )
            )

    async def unsubscribe_to_forum(
        self, forum_id: int, user_id: int, raise_on_missing: bool = True
    ) -> None:
        async with self._work_scoped_session() as session:
            result: int | None = (
                await session.execute(
                    delete(ForumSubscription)
                    .where(
                        ForumSubscription.user_id == user_id,
                        ForumSubscription.forum_id == forum_id,
                    )
                    .returning(ForumSubscription.user_id)
                )
            ).scalar_one_or_none()

            if not result and raise_on_missing:
                raise ResourceDeletedError("Forum already unsubscribed from")
