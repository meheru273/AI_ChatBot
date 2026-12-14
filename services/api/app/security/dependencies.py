"""Route guards."""

from __future__ import annotations

from fastapi import HTTPException, Request

from app.security.principal import Principal, current_principal
from app.security.ratelimit import CHAT_ANONYMOUS, CHAT_SIGNED_IN


def require(*roles: str):
    """A dependency that admits only these roles, and returns the caller."""

    async def guard() -> Principal:
        principal = current_principal()
        if principal is None:
            raise HTTPException(401, "Sign in first", {"WWW-Authenticate": "Bearer"})
        if principal.role not in roles:
            raise HTTPException(403, f"Needs role: {' or '.join(roles)}")
        return principal

    return guard


async def limit_chat(request: Request) -> None:
    """Per user when signed in, per address when not."""
    if principal := current_principal():
        wait = CHAT_SIGNED_IN.take(f"{principal.tenant}:{principal.user_id}")
    else:
        wait = CHAT_ANONYMOUS.take(request.client.host if request.client else "unknown")
    if wait:
        raise HTTPException(
            429,
            "You're sending messages too quickly. Please wait a moment.",
            {"Retry-After": str(round(wait) + 1)},
        )
