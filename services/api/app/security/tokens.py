"""Access tokens: signed JWTs carrying tenant, user and role.

Symmetric (HS256) with one secret, because this API both issues development
tokens and checks them. With a real identity provider, `verify` would use its
public keys (RS256) and `issue` would go away; nothing else would change.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import get_args

import jwt

from app.config import get_settings
from app.security.principal import Principal
from app.tools import Role

ISSUER = "banchan"
AUDIENCE = "banchan-api"
LIFETIME = timedelta(hours=8)
# `customer` is the anonymous role: nobody holds a token for it.
ROLES = [r for r in get_args(Role) if r != "customer"]


class InvalidToken(Exception):
    """Safe to show the caller: says nothing about why beyond the basics."""


def _secret() -> str:
    secret = get_settings().jwt_secret
    if not secret:
        raise InvalidToken("sign-in is not configured on this server")
    return secret


def issue(principal: Principal, lifetime: timedelta = LIFETIME) -> str:
    now = datetime.now(UTC)
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": principal.user_id,
        "tenant": principal.tenant,
        "role": principal.role,
        "iat": now,
        "exp": now + lifetime,
    }
    return jwt.encode(claims, _secret(), algorithm="HS256")


def verify(token: str) -> Principal:
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=["HS256"],  # never taken from the token's own header
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["exp", "sub", "tenant", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise InvalidToken("token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise InvalidToken("token is not valid") from exc
    if claims["role"] not in ROLES:
        raise InvalidToken("token is not valid")
    return Principal(claims["tenant"], claims["sub"], claims["role"])
