"""Requests made as somebody."""

from __future__ import annotations

from app.security.principal import Principal
from app.security.tokens import issue


def signed_in(user: str, role: str = "member", tenant: str = "banchan") -> dict:
    """Request headers for this user."""
    return {"Authorization": f"Bearer {issue(Principal(tenant, user, role))}"}
