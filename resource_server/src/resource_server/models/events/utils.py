from typing import Any

from sqlalchemy.orm import InstrumentedAttribute


def derive_sqla_instrumented_attribute_column_name(
    c: InstrumentedAttribute[Any],
) -> str:
    return c.key
