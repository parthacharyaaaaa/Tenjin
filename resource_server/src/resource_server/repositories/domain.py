from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import override

from auxillary.data_structures.repository import AbstractWorkRepository
from auxillary.mixins.metaclass import AntiSingletonMixin
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(slots=True)
class AbstractResourceWorkRepository(
    AbstractWorkRepository, AntiSingletonMixin, abstract=True
):
    """
    Abstraction over `AbstractWorkRepository` to transform pre-defined SQLA errors to domain-comprehensive errors
    """

    exception_mapping: Mapping[type[SQLAlchemyError], type[Exception]] = field(
        default_factory=dict
    )

    @override
    @asynccontextmanager
    async def _work_scoped_session(self) -> AsyncGenerator[AsyncSession]:
        if (session := self._work_session.get()) is not None:
            yield session
            return

        async with self.session_maker() as session:
            try:
                yield session
            except SQLAlchemyError as sqla_error:
                mapped_exception = self.exception_mapping.get(type(sqla_error))
                if not mapped_exception:
                    raise sqla_error
                raise mapped_exception from sqla_error
            except Exception:
                raise
            else:
                await session.commit()
