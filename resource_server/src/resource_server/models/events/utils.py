from typing import Any

from sqlalchemy.orm import InstrumentedAttribute

from resource_server.models.database import Base


def derive_sqla_instrumented_attribute_column_name(
    c: InstrumentedAttribute[Any],
) -> str:
    return c.key


def derive_sqla_relation_name(c: type[Base]) -> str:
    return c.__tablename__
