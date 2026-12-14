"""The Postgres checkpointer: agent threads that survive a process restart.

After every graph step LangGraph writes the thread's state (messages, plan,
files, summary, token count) here. A thread killed mid-task resumes from its
last completed step when invoked again with the same thread id.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.config import get_settings

SCHEMA_OPTION = "options=-csearch_path%3Dagent"  # migration 0005


@asynccontextmanager
async def open_checkpointer() -> AsyncIterator[AsyncPostgresSaver]:
    dsn = get_settings().postgres_app_dsn
    dsn += ("&" if "?" in dsn else "?") + SCHEMA_OPTION
    async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
        await saver.setup()  # idempotent: creates or migrates its tables
        yield saver
