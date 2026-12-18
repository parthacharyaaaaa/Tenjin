from ipaddress import ip_address
from typing import Annotated, Self

import jwt
from auxillary.mixins.annotations import timedelta_days, timedelta_ms, timedelta_s
from auxillary.mixins.cache_config import BasicCacheTTLConfig, BasicNegativeCacheConfig
from auxillary.mixins.db_config import (
    BasicPostgresDatabaseConfigMixin,
    BasicSQLAlchemyConfigMixin,
)
from auxillary.mixins.redis_config import BasicRedisConfigMixin
from cryptography.hazmat.primitives.serialization import (
    PublicFormat,
)
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    Field,
    model_validator,
)
from pydantic.config import ConfigDict

from resource_server.config.constants import DOMAIN_REGEX


def _verify_hostname(s: str) -> str:
    try:
        return str(ip_address(s))
    except ValueError:
        pass
    if not DOMAIN_REGEX.match(s.strip().lower()):
        raise ValueError(f"Incorrect application/logical name: {s}")
    return s


def _verify_b64_compatible(arg: int) -> int:
    if arg % 4 != 0:
        raise ValueError(f"Base 64 string length must be multiple of 4, got {arg}")
    return arg


class CoreConfig(BaseModel):
    APPLICATION_ROOT: Annotated[str, Field(frozen=True)]
    PORT: Annotated[int, Field(frozen=True, ge=1024, le=65_535)]

    AUTH_SERVER_NAME: str


class SQLAlchemyConfig(BasicSQLAlchemyConfigMixin, BaseModel): ...


class DatabaseConfig(BasicPostgresDatabaseConfigMixin, BaseModel):
    SQLALCHEMY: SQLAlchemyConfig


class BaseRedisConfig(BasicRedisConfigMixin, BaseModel): ...


class RedisConfig(BaseModel):
    APP: Annotated[BaseRedisConfig, Field(alias="app")]
    AUTH: Annotated[BaseRedisConfig, Field(alias="auth")]


class CacheConfig(BasicCacheTTLConfig, BasicNegativeCacheConfig, BaseModel):
    TTL_OPERATIONAL_LOCK: timedelta_ms

    # Fetch locks, for thundering herds
    TTL_FETCH_LOCK: timedelta_ms
    FETCH_WAITING_INITIAL_INTERVAL: timedelta_ms
    FETCH_MAX_WAITING_INTERVAL: timedelta_ms
    FETCH_WAITING_EXPONENT: Annotated[int, Field(ge=1, default=2)]
    FETCH_WAITING_MAX_INTERVALS: Annotated[int, Field(ge=1)]
    FETCH_MAX_RETRIES: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def validate_fetch_lock_times(self) -> Self:
        max_waiting_time: float = sum(
            (
                self.FETCH_WAITING_INITIAL_INTERVAL.total_seconds()
                * self.FETCH_WAITING_JITTER.total_seconds()
                ** self.FETCH_WAITING_EXPONENT
            )
            for _ in range(self.FETCH_WAITING_MAX_INTERVALS)
        )
        if self.FETCH_WAITING_JITTER > self.FETCH_WAITING_INITIAL_INTERVAL:
            raise ValueError(
                " ".join(
                    (
                        f"Jitter ({self.FETCH_WAITING_JITTER})",
                        "cannot be greater than initial waiting",
                        f"time {self.FETCH_WAITING_INITIAL_INTERVAL}",
                    )
                )
            )

        if max_waiting_time > self.TTL_FETCH_LOCK.total_seconds():
            raise ValueError(
                " ".join(
                    (
                        f"Fetch lock lifespan {self.TTL_FETCH_LOCK}",
                        "Must be greater than highest possible",
                        f"waiting time ({max_waiting_time})",
                    )
                )
            )
        return self


class BusinessConfig(BaseModel):
    ACCOUNT_RECOVERY_PERIOD: timedelta_days
    PASSWORD_TOKEN_MAX_AGE: timedelta_s
    ACCOUNT_AUDIT_THRESHOLD: timedelta_days

    PAGINATION_SIZE: Annotated[int, Field(ge=1)]
    PAGINATION_CURSOR_LENGTH: Annotated[
        int, Field(ge=4), AfterValidator(_verify_b64_compatible)
    ]
    EMAIL_ADDRESS: Annotated[
        str, Field(min_length=4, max_length=254), BeforeValidator(lambda x: x.strip())
    ]


class JWKSConfig(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    JWKS_ENDPOINT: str
    JWKS_REQUEST_TIMEOUT: timedelta_s
    JWKS_POLL_INTERVAL: timedelta_s
    UPDATION_LOCK_LIFESPAN: timedelta_s

    # Updation-related attributes
    JWKS_UPDATE_STREAM_NAME: str
    JWKS_UPDATE_LISTENER_GROUP_NAME: Annotated[
        str, Field(frozen=True, default="jwks_updation")
    ]

    KEY_ANNOUNCEMENT_DURATION: timedelta_s
    MAX_GLOBAL_MAPPING_POLLS: Annotated[int, Field(ge=1)]
    MIN_GLOBAL_MAPPING_POLL_INTERVAL: timedelta_s
    MAX_GLOBAL_MAPPING_POLL_INTERVAL: timedelta_s
    SLAVE_WAIT_INTERVAL: timedelta_s

    KEY_LEEWAY: timedelta_s
    ALLOWED_ALGORITHMS: Annotated[
        frozenset[str], BeforeValidator(lambda x: frozenset(i.upper() for i in x))
    ]

    LOCAL_PUBKEY_ENCODING: Annotated[
        PublicFormat, Field(default=PublicFormat.SubjectPublicKeyInfo)
    ]

    @model_validator(mode="after")
    def validate_algorithms(self) -> Self:
        if unsupported_algs := self.ALLOWED_ALGORITHMS - set(
            jwt.PyJWS().get_algorithms()
        ):
            raise ValueError(f"Unsupported algorithms: {', '.join(unsupported_algs)}")
        return self

    @model_validator(mode="after")
    def validate_global_mapping_polling_intervals(self) -> Self:
        if (
            self.MIN_GLOBAL_MAPPING_POLL_INTERVAL
            > self.MAX_GLOBAL_MAPPING_POLL_INTERVAL
        ):
            raise ValueError(
                "Minimum polling interval greater than maximum polling interval"
            )
        return self
