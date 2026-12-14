"""A thread killed mid-task resumes from its last saved step (Postgres checkpointer).

The "kill" is an exception that no handler catches (a BaseException, like the
KeyboardInterrupt a Ctrl+C raises), thrown inside a tool on its first run. The
graph run dies with the model's step saved and the tool step unfinished. A new
graph, as after a restart, resumes the thread: it re-runs only the unfinished
tool step and never repeats the model call that came before it.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

import psycopg
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from app.db.checkpoints import open_checkpointer
from app.harness import Planning, build_harness

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def event_loop_policy():
    # psycopg's async driver can't use Windows' default Proactor event loop.
    if sys.platform == "win32":
        return asyncio.WindowsSelectorEventLoopPolicy()
    return asyncio.DefaultEventLoopPolicy()


class Killed(BaseException):
    """Escapes every `except Exception`, as a process kill would."""


class Model:
    """Calls the tool once, then answers. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            return AIMessage(
                content="", tool_calls=[{"name": "slow_report", "args": {}, "id": "c1"}]
            )
        return AIMessage(content="Report: Hayes 112 orders.")


async def test_a_killed_run_resumes_without_repeating_finished_steps():
    runs = {"tool": 0}

    @tool
    def slow_report() -> str:
        """A report that dies the first time it runs."""
        runs["tool"] += 1
        if runs["tool"] == 1:
            raise Killed
        return "Hayes: 112 orders"

    try:
        async with open_checkpointer() as saver:
            thread = {"configurable": {"thread_id": f"test:{uuid.uuid4()}"}}
            model = Model()

            def build():
                return build_harness(
                    model=model,
                    prompt="base",
                    tools=[slow_report],
                    middleware=[Planning()],
                    checkpointer=saver,
                )

            with pytest.raises(Killed):
                await build().ainvoke({"messages": [HumanMessage("report")]}, thread)

            restarted = build()
            assert (await restarted.aget_state(thread)).next == ("tools",)

            state = await restarted.ainvoke(None, thread)

            assert state["messages"][-1].content == "Report: Hayes 112 orders."
            assert model.calls == 2  # the first model call was not repeated
            assert runs["tool"] == 2  # only the unfinished step ran again
            await saver.adelete_thread(thread["configurable"]["thread_id"])
    except psycopg.OperationalError as exc:
        if os.environ.get("CI"):
            pytest.fail(f"Postgres unreachable in CI: {exc}")
        pytest.skip("Postgres not running: docker compose --profile core up -d")
