from typing import ClassVar, Final, LiteralString

from auxillary.data_structures.dto import AbstractResult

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
