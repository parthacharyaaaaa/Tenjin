from typing import Any, ClassVar, LiteralString, override

import orjson
from auxillary.data_structures.dto import AbstractResult
from auxillary.utils import json_repr
from redis.typing import EncodableT, FieldT
from sqlalchemy.sql.schema import Sequence
from sqlalchemy.util.typing import Final

_RESOURCE_NAME_PLACEHOLDER_SENTINEL: Final[LiteralString] = "__NONE__"


class AbstractDTO(AbstractResult):
    resource_name: ClassVar[str] = _RESOURCE_NAME_PLACEHOLDER_SENTINEL

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs):
        super().__pydantic_init_subclass__(**kwargs)
        if (
            not cls.resource_name
            or cls.resource_name == _RESOURCE_NAME_PLACEHOLDER_SENTINEL
        ):
            raise ValueError("Missing class variable: resource_name")

    @override
    def __cache_repr__(self) -> dict[FieldT, EncodableT]:
        mapping: Final[dict[str, Any]] = json_repr(self)

        return {
            k: orjson.dumps(v) if issubclass(type(v), Sequence) else v
            for k, v in mapping.items()
        }
