import asyncio
import random
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from auth_server.config.sub_config import WritebackConfig
from auxillary.data_structures.locks.exceptions import LockAcquiredError
from auxillary.data_structures.locks.typing import (
    SupportsBasicLockContext,
    SupportsDistributedLocking,
)

T = TypeVar("T")


@asynccontextmanager
async def script_context_manager(
    core_function: Callable[[], Coroutine[T, Any, Any]],
    lock_manager: SupportsDistributedLocking,
    writeback_config: WritebackConfig,
) -> AsyncGenerator[T]:
    lock: SupportsBasicLockContext = await lock_manager.lock(
        writeback_config.LOCK_NAME,
        writeback_config.LOCK_VALUE,
        int(writeback_config.LOCK_DURATION.total_seconds()),
    )
    if lock.valid:
        async with lock:
            result: T = await core_function()
    else:
        raise LockAcquiredError(f"Failed to acquire lock: {writeback_config.LOCK_NAME}")
    yield result
    await asyncio.sleep(
        random.uniform(
            writeback_config.MIN_INTERVAL.total_seconds(),
            writeback_config.MAX_INTERVAL.total_seconds(),
        )  # nosec
    )
