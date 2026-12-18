from dataclasses import dataclass
from datetime import UTC, datetime

from auxillary.utils import normalize_optional_datetime
from sqlalchemy import ColumnElement, Row, and_, delete, insert, select, update

from resource_server.datastructures.exceptions import ResourceDeletedError
from resource_server.models.data_transport.user import PrivateUserResult, UserResult
from resource_server.models.database import PasswordRecoveryToken, User, UserTicket
from resource_server.repositories.domain import AbstractResourceWorkRepository


@dataclass(slots=True)
class UserRepository(AbstractResourceWorkRepository):
    async def add_user(
        self,
        username: str,
        email: str,
        password: bytes | bytearray,
        *,
        time_joined: datetime | None = None,
    ) -> UserResult:
        async with self._work_scoped_session() as session:
            user: User = (
                await session.execute(
                    insert(User).values(
                        username=username,
                        email=email,
                        pw_hash=password,
                        time_joined=normalize_optional_datetime(time_joined),
                    )
                )
            ).scalar_one()

            return UserResult.construct_from_orm(user)

    async def get_user(self, user_id: int) -> UserResult | None:
        async with self._work_scoped_session() as session:
            user: User | None = (
                await session.execute(
                    select(User).where(
                        (User.id_ == user_id) & (User.deleted.is_(False))
                    )
                )
            ).scalar_one_or_none()

            if not user:
                return None

            return UserResult.construct_from_orm(user)

    async def get_user_by_identity(self, username: str, email: str) -> list[UserResult]:
        async with self._work_scoped_session() as session:
            users: list[User] = list(
                (
                    await session.execute(
                        select(User).where(
                            (User.username == username) | (User.email == email)
                        )
                    )
                )
                .scalars()
                .all()
            )

            return [UserResult.construct_from_orm(user) for user in users]

    async def get_user_by_username(
        self,
        username: str,
    ) -> UserResult | None:
        async with self._work_scoped_session() as session:
            user: User | None = (
                await session.execute(
                    select(User).where(
                        (User.username == username) & (User.deleted.is_(False))
                    )
                )
            ).scalar_one_or_none()

            if not user:
                return None

            return UserResult.construct_from_orm(user)

    async def get_user_by_email(
        self,
        email: str,
    ) -> UserResult | None:
        async with self._work_scoped_session() as session:
            user: User | None = (
                await session.execute(
                    select(User).where(
                        (User.email == email) & (User.deleted.is_(False))
                    )
                )
            ).scalar_one_or_none()

            if not user:
                return None

            return UserResult.construct_from_orm(user)

    async def set_password_recovery_token(
        self, user_id: int, url_hash: str, expiry: datetime
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                delete(PasswordRecoveryToken).where(
                    PasswordRecoveryToken.user_id == user_id
                )
            )
            await session.execute(
                insert(PasswordRecoveryToken).values(
                    user_id=user_id, expiry=expiry, url_hash=url_hash
                )
            )

    async def get_user_password_recovery_token(
        self, user_id: int
    ) -> tuple[UserResult | None, tuple[str, datetime] | tuple[None, None]]:
        async with self._work_scoped_session() as session:
            res: Row[tuple[User, str, datetime]] | None = (
                await session.execute(
                    select(
                        User,
                        PasswordRecoveryToken.url_hash,
                        PasswordRecoveryToken.expiry,
                    )
                    .select_from(User)
                    .outerjoin(
                        PasswordRecoveryToken, PasswordRecoveryToken.user_id == User.id_
                    )
                    .where(User.id_ == user_id)
                )
            ).first()

            if not res:
                return None, (None, None)

            user, url_hash, expiry = res.tuple()

            return UserResult.construct_from_orm(user), (url_hash, expiry)

    async def update_password(
        self, user_id: int, password_hash: bytes | bytearray
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                update(User)
                .where(User.id_ == user_id)
                .values(pw_hash=bytes(password_hash))
            )

            await session.execute(
                delete(PasswordRecoveryToken).where(User.id_ == user_id)
            )

    async def get_user_password(self, user_id: int) -> bytes:
        async with self._work_scoped_session() as session:
            return (
                await session.execute(select(User.pw_hash).where(User.id_ == user_id))
            ).scalar_one()

    async def delete_user(
        self,
        user_id: int,
        deletion_time: datetime | None = None,
        *,
        raise_on_missing: bool = True,
    ) -> None:
        deletion_time = deletion_time or datetime.now(UTC)
        async with self._work_scoped_session() as session:
            result: int | None = (
                await session.execute(
                    update(User)
                    .where(User.id_ == user_id, User.time_deleted.isnot(None))
                    .values(deleted=True, time_deleted=deletion_time)
                    .returning(User.id_)
                )
            ).scalar_one_or_none()
        if result is None and raise_on_missing:
            raise ResourceDeletedError("User already deleted")

    async def get_full_user_profile(
        self, username: str, *, skip_deleted: bool = False
    ) -> PrivateUserResult | None:
        where_clauses: list[ColumnElement] = [User.username == username]
        if skip_deleted:
            where_clauses.append(User.deleted.is_(False))

        async with self._work_scoped_session() as session:
            user: User | None = (
                await session.execute(select(User).where(and_(*where_clauses)))
            ).scalar_one_or_none()

            if not user:
                return None

            return PrivateUserResult.construct_from_orm(user)

    async def recover_user(self, user_id: int) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                update(User)
                .where(User.id_ == user_id)
                .values(deleted=False, time_deleted=None)
            )

    async def update_login(
        self, user_id: int, login_time: datetime | None = None
    ) -> None:
        if login_time and login_time.tzinfo != UTC:
            login_time = login_time.astimezone(tz=UTC)
        elif not login_time:
            login_time = datetime.now(UTC)

        async with self._work_scoped_session() as session:
            await session.execute(
                update(User).where(User.id_ == user_id).values(last_login=login_time)
            )

    async def create_user_ticket(
        self, user_email: str, description: str, time_raised: datetime | None = None
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                insert(UserTicket).values(
                    email=user_email,
                    description=description,
                    time_raised=normalize_optional_datetime(time_raised),
                )
            )
