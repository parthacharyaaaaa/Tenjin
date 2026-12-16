from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4


def generate_url_token() -> str:
    temp_url = uuid4().hex + datetime.now(UTC).strftime("%d%m%y%H%M%S")
    return sha256(temp_url.encode()).digest().decode("utf-8")


def normalize_optional_datetime(d: datetime | None) -> datetime:
    if d and d.tzinfo != UTC:
        d = d.astimezone(UTC)
    else:
        d = datetime.now(UTC)
    return d
