"""The verified caller, available anywhere below the request."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from app.tenancy import as_tenant
from app.tools import Role


@dataclass(frozen=True)
class Principal:
    tenant: str
    user_id: str
    role: Role


_caller: ContextVar[Principal | None] = ContextVar("caller", default=None)


def current_principal() -> Principal | None:
    """None for an anonymous chat, and for workers and the command line."""
    return _caller.get()


@contextmanager
def acting_as(principal: Principal) -> Iterator[None]:
    """Everything inside runs as this caller, in this caller's tenant."""
    token = _caller.set(principal)
    try:
        with as_tenant(principal.tenant):
            yield
    finally:
        _caller.reset(token)
