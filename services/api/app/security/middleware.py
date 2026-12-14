"""Authentication, before any route runs.

Plain ASGI rather than a FastAPI dependency, so the caller's identity also
covers the streamed body of a response, and the MCP gateway can reuse it.
"""

from __future__ import annotations

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.security.principal import acting_as
from app.security.tokens import InvalidToken, verify


class Authenticate:
    """No token: anonymous (or 401 if `required`). A bad token is always 401,
    never quietly downgraded to anonymous."""

    def __init__(self, app: ASGIApp, required: bool = False) -> None:
        self.app, self.required = app, required

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        header = Headers(scope=scope).get("authorization")
        if header is None and not self.required:
            return await self.app(scope, receive, send)
        try:
            scheme, _, token = (header or "").partition(" ")
            if scheme.lower() != "bearer" or not token:
                raise InvalidToken("a bearer token is required")
            principal = verify(token)
        except InvalidToken as exc:
            refusal = JSONResponse(
                {"detail": str(exc)}, 401, headers={"WWW-Authenticate": "Bearer"}
            )
            return await refusal(scope, receive, send)
        with acting_as(principal):
            await self.app(scope, receive, send)
