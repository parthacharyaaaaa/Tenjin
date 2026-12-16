from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Sequence

from sqlalchemy import ColumnElement, Row, UnaryExpression, and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.expression import delete, insert

from resource_server.datastructures.exceptions import (
    ResourceDeletedError,
)
from resource_server.datastructures.requests import SortOption
from resource_server.models.data_transport.anime import AnimeResult
from resource_server.models.database import (
    Anime,
    AnimeGenre,
    AnimeSubscription,
    Genre,
    StreamLink,
)
from resource_server.repositories.domain import AbstractResourceWorkRepository
from resource_server.utils.helpers import normalize_optional_datetime


@dataclass(slots=True)
class AnimeRepository(AbstractResourceWorkRepository):
    async def get_anime(self, anime_id: int) -> AnimeResult | None:
        async with self._work_scoped_session() as session:
            anime: Anime | None = (
                await session.execute(select(Anime).where(Anime.id_ == anime_id))
            ).scalar_one_or_none()
            if not anime:
                return None

            genres, stream_links = await self.get_anime_details(
                anime_id, session=session
            )

            return AnimeResult.construct_from_orm(anime, genres, stream_links)

    async def get_anime_details(
        self, anime_id: int, *, session: AsyncSession | None = None
    ) -> tuple[list[Genre], list[StreamLink]]:
        local_only_session: bool = session is None
        session = session or self.session_maker()

        try:
            genres: list[Genre] = list(
                (
                    await session.execute(
                        select(Genre)
                        .join(AnimeGenre, AnimeGenre.genre_id == Genre.id_)
                        .where(AnimeGenre.anime_id == anime_id)
                    )
                )
                .scalars()
                .all()
            )

            stream_links: list[StreamLink] = list(
                (
                    await session.execute(
                        select(StreamLink).where(StreamLink.anime_id == anime_id)
                    )
                )
                .scalars()
                .all()
            )

            return genres, stream_links
        finally:
            if local_only_session:
                await session.close()

    async def check_subscription(self, anime_id: int, user_id: int) -> bool:
        async with self._work_scoped_session() as session:
            subscription: AnimeSubscription | None = (
                await session.execute(
                    select(AnimeSubscription).where(
                        (AnimeSubscription.user_id == user_id)
                        & (AnimeSubscription.anime_id == anime_id)
                    )
                )
            ).scalar_one_or_none()

            return bool(subscription)

    @staticmethod
    def _order_anime_streams(
        stream_links: list[StreamLink],
    ) -> dict[int, list[StreamLink]]:
        anime_stream_links: defaultdict[int, list[StreamLink]] = defaultdict(list)
        for stream_link in stream_links:
            anime_stream_links[stream_link.anime_id].append(stream_link)
        return dict(anime_stream_links)

    @staticmethod
    def _order_anime_genres(
        genres: Sequence[Row[tuple[int, Genre]]],
    ) -> dict[int, list[Genre]]:
        genres_by_anime: dict[int, list[Genre]] = defaultdict(list)
        for anime_id, genre in genres:
            genres_by_anime[anime_id].append(genre)
        return dict(genres_by_anime)

    async def get_animes_details(
        self, anime_ids: Sequence[int]
    ) -> tuple[dict[int, list[Genre]], dict[int, list[StreamLink]]]:
        async with self._work_scoped_session() as session:
            genres_result: list[Row[tuple[int, Genre]]] = list(
                (
                    await session.execute(
                        select(AnimeGenre.anime_id, Genre)
                        .select_from(AnimeGenre)
                        .join(Genre, AnimeGenre.genre_id == Genre.id_)
                        .where(AnimeGenre.anime_id.in_(anime_ids))
                    )
                ).all()
            )
            anime_genres: dict[int, list[Genre]] = self._order_anime_genres(
                genres_result
            )

            stream_links: list[StreamLink] = list(
                (
                    await session.execute(
                        select(StreamLink).where(StreamLink.anime_id.in_(anime_ids))
                    )
                )
                .scalars()
                .all()
            )

            anime_stream_links: dict[int, list[StreamLink]] = self._order_anime_streams(
                stream_links
            )

            return anime_genres, anime_stream_links

    async def get_animes(
        self,
        cursor: int = 0,
        search_param: str | None = None,
        genres: list[Genre] | None = None,
    ) -> list[AnimeResult]:
        where_clauses: list[ColumnElement] = [Anime.id_ > cursor]
        if search_param:
            where_clauses.append(Anime.title.ilike(f"%{search_param}%"))

        animes: list[Anime] = []
        stream_links: list[StreamLink] = []
        anime_genres: dict[int, list[Genre]] = {}
        async with self._work_scoped_session() as session:
            if genres:
                animes = list(
                    (await session.execute(select(Anime).where(and_(*where_clauses))))
                    .scalars()
                    .all()
                )
                anime_ids: list[int] = [a.id_ for a in animes]
            else:
                animes = list(
                    (await session.execute(select(Anime).where(and_(*where_clauses))))
                    .scalars()
                    .all()
                )
                anime_ids: list[int] = [a.id_ for a in animes]

                genres_result: list[Row[tuple[int, Genre]]] = list(
                    (
                        await session.execute(
                            select(AnimeGenre.anime_id, Genre)
                            .select_from(AnimeGenre)
                            .join(Genre, AnimeGenre.genre_id == Genre.id_)
                            .where(AnimeGenre.anime_id.in_(anime_ids))
                        )
                    ).all()
                )
                anime_genres = self._order_anime_genres(genres_result)

            stream_links: list[StreamLink] = list(
                (
                    await session.execute(
                        select(StreamLink).where(StreamLink.anime_id.in_(anime_ids))
                    )
                )
                .scalars()
                .all()
            )

            anime_stream_links: dict[int, list[StreamLink]] = self._order_anime_streams(
                stream_links
            )

            if genres:
                return [
                    AnimeResult.construct_from_orm(
                        anime, genres, anime_stream_links[anime.id_]
                    )
                    for anime in animes
                ]
            return [
                AnimeResult.construct_from_orm(
                    anime, anime_genres[anime.id_], anime_stream_links[anime.id_]
                )
                for anime in animes
            ]

    async def get_user_animes(
        self,
        user_id: int,
        limit: int,
        cursor: int = 0,
        sort_option: SortOption = SortOption.DESCENDING,
    ):
        order_clause: Callable[[], UnaryExpression] = (
            AnimeSubscription.time_subscribed.desc
        )
        if sort_option == SortOption.ASCENDING:
            order_clause = AnimeSubscription.time_subscribed.asc

        async with self._work_scoped_session() as session:
            animes: list[Anime] = list(
                (
                    await session.execute(
                        select(Anime)
                        .select_from(AnimeSubscription)
                        .join(Anime, Anime.id_ == AnimeSubscription.anime_id)
                        .where(
                            (AnimeSubscription.user_id == user_id)
                            & (AnimeSubscription.anime_id > cursor)
                        )
                        .order_by(order_clause)
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )

            anime_ids: tuple[int, ...] = tuple(a.id_ for a in animes)

            genres, stream_links = await self.get_animes_details(anime_ids)

            return [
                AnimeResult.construct_from_orm(
                    anime, genres[anime.id_], stream_links[anime.id_]
                )
                for anime in animes
            ]

    async def subscribe_to_anime(
        self, anime_id: int, user_id: int, subscription_time: datetime | None = None
    ) -> None:
        async with self._work_scoped_session() as session:
            await session.execute(
                insert(AnimeSubscription).values(
                    user_id=user_id,
                    anime_id=anime_id,
                    time_subscribed=normalize_optional_datetime(subscription_time),
                )
            )

    async def unsubscribe_to_anime(
        self, anime_id: int, user_id: int, raise_on_missing: bool = True
    ) -> None:
        async with self._work_scoped_session() as session:
            result = await session.execute(
                delete(AnimeSubscription)
                .where(
                    AnimeSubscription.user_id == user_id,
                    AnimeSubscription.anime_id == anime_id,
                )
                .returning(AnimeSubscription.anime_id)
            )
        if result.scalar_one_or_none() is not None and raise_on_missing:
            raise ResourceDeletedError("Anime already unsubscribed")
