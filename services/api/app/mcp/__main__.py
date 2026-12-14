"""Serve the MCP servers.

    uv run python -m app.mcp               # all five: localhost:8100/<domain>/mcp
    uv run python -m app.mcp menu --stdio  # one, over stdio (Claude Desktop, Inspector)

All five share one process over HTTP: five Python processes would cost five
times the memory for no isolation that matters on a laptop.
"""

from __future__ import annotations

import argparse
import contextlib

import anyio
import uvicorn
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.types import ASGIApp

from app.db.mongo import init_mongo
from app.mcp.servers import DOMAINS, build_server
from app.security import audit
from app.security.middleware import Authenticate

PORT = 8100


def http_app() -> ASGIApp:
    """The gateway: no valid token, no tools."""
    # Stateless: every request is handled under its own token. A session would
    # keep running as whoever opened it, whatever token came later.
    apps = {
        domain: build_server(domain).streamable_http_app(stateless_http=True)
        for domain in DOMAINS
    }

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette):
        await init_mongo()
        # Mounted apps don't run their own lifespans; each one starts the
        # session manager its transport needs.
        async with contextlib.AsyncExitStack() as stack:
            for app in apps.values():
                await stack.enter_async_context(app.router.lifespan_context(app))
            yield
        audit.flush()

    routes = [Mount(f"/{domain}", app=app) for domain, app in apps.items()]
    return Authenticate(Starlette(routes=routes, lifespan=lifespan), required=True)


async def serve_stdio(domain: str) -> None:
    await init_mongo()
    await build_server(domain).run_stdio_async()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.mcp")
    parser.add_argument("domain", nargs="?", choices=list(DOMAINS))
    parser.add_argument("--stdio", action="store_true")
    args = parser.parse_args()
    if args.stdio:
        if not args.domain:
            parser.error("--stdio serves one domain: name it")
        anyio.run(serve_stdio, args.domain)
    else:
        uvicorn.run(http_app(), host="127.0.0.1", port=PORT)


if __name__ == "__main__":
    main()
