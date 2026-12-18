from collections.abc import Callable
from types import MappingProxyType
from typing import Annotated, Any, ClassVar, Mapping, Protocol, Self

import orjson
from pydantic import BaseModel, Field
from pydantic.config import ConfigDict
from redis.typing import EncodableT, FieldT
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.util.typing import Final

from auxillary.utils import json_repr

type t_casting_function = Callable[[Any], Any]


class CastingFunction(Protocol):
    def __call__(self, arg: Any, *args, **kwargs) -> Any: ...


INT64_MIN: Final[int] = -(2**63)
INT64_MAX: Final[int] = 2**63 - 1

type int64 = Annotated[int, Field(ge=INT64_MIN, le=INT64_MAX)]
type uint64 = Annotated[int, Field(ge=0, le=INT64_MAX)]


def _cached_boolean_pyserializer(b: str) -> bool:
    return bool(int(b))


class AbstractResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    resource_name: ClassVar[str]

    _casting_mapping: ClassVar[
        MappingProxyType[type, tuple[t_casting_function, t_casting_function]]
    ] = MappingProxyType(
        {
            list: (orjson.dumps, orjson.loads),
            tuple: (orjson.dumps, orjson.loads),
            bool: (int, _cached_boolean_pyserializer),
        }
    )
    _default_casting_tuple: ClassVar[tuple[t_casting_function, t_casting_function]] = (
        lambda x: x,
        lambda x: x,
    )  # Genuinely what am I doing man

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs):
        super().__pydantic_init_subclass__(**kwargs)
        resource_name = getattr(cls, "resource_name", None)
        if resource_name is None:
            raise ValueError("Missing class variable: resource_name")
        if not isinstance(resource_name, str):
            raise ValueError("resource_name class variable should be str instance")

    @classmethod
    def construct_from_cache(
        cls, mapping: Mapping[str, Any], /, *args, **kwargs
    ) -> Self:
        return cls.model_validate(
            {
                k: cls._casting_mapping.get(type(v), cls._default_casting_tuple)[1](v)
                for k, v in mapping.items()
            }
        )

    @classmethod
    def construct_from_orm(cls, obj: DeclarativeBase, /, *args, **kwargs) -> Self:
        return cls.model_validate(obj)

    def __json_repr__(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def __cache_repr__(self) -> dict[FieldT, EncodableT]:
        mapping: Final[dict[str, Any]] = json_repr(self)
        return {
            k: self._casting_mapping.get(type(v), self._default_casting_tuple)[0](v)
            for k, v in mapping.items()
        }
