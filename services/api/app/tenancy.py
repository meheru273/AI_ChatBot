"""Which tenant the current work belongs to.

Request handlers and workers set it once; everything below (tools, retrieval,
memory) reads it, so no function has to pass a tenant id along. A context
variable follows `await` and `asyncio.to_thread`, and never leaks between
concurrent requests.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from app.config import get_settings

_tenant: ContextVar[str | None] = ContextVar("tenant", default=None)


def current_tenant() -> str:
    return _tenant.get() or get_settings().tenant_id


@contextmanager
def as_tenant(tenant_id: str) -> Iterator[None]:
    token = _tenant.set(tenant_id)
    try:
        yield
    finally:
        _tenant.reset(token)
