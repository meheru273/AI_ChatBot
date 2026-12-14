"""Run the manager copilot from the terminal, on a durable thread.

    uv run python -m app.copilot "Why was Hayes quieter than Uxbridge on Friday?"
    uv run python -m app.copilot --thread fri-1 "..."   # name the thread
    uv run python -m app.copilot --resume fri-1         # continue a killed run

Progress (plan, tool calls, subagent briefs) is printed as it happens. Kill
it with Ctrl+C at any point; --resume picks up from the last saved step.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import uuid

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.copilot.agent import build_copilot
from app.db.checkpoints import open_checkpointer
from app.db.mongo import init_mongo
from app.tenancy import current_tenant

STEPS = 120  # graph steps per run: about fifty tool calls


def show(update: dict) -> None:
    for node, change in update.items():
        for message in (change or {}).get("messages", []):
            if isinstance(message, AIMessage):
                for call in message.tool_calls:
                    print(f"  -> {call['name']}({str(call['args'])[:140]})")
            elif isinstance(message, ToolMessage):
                preview = str(message.content)[:120].replace("\n", " ")
                print(f"  <- {message.name}: {preview}")
        if (change or {}).get("todos"):
            print(
                "  plan: "
                + " | ".join(f"[{t['status']}] {t['content']}" for t in change["todos"])
            )
        if node == "prepare" and (change or {}).get("summary"):
            print("  (context compacted)")


async def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.copilot")
    parser.add_argument("question", nargs="?")
    parser.add_argument("--thread", help="thread name (default: a new one)")
    parser.add_argument("--resume", metavar="THREAD", help="continue a stopped thread")
    args = parser.parse_args()
    if not (args.question or args.resume):
        parser.error("give a question, or --resume THREAD")

    await init_mongo()
    name = args.resume or args.thread or uuid.uuid4().hex[:8]
    config = {
        "configurable": {"thread_id": f"{current_tenant()}:{name}"},
        "recursion_limit": STEPS,
    }
    async with open_checkpointer() as saver:
        copilot = build_copilot(checkpointer=saver)
        if args.resume:
            snapshot = await copilot.aget_state(config)
            if not snapshot.next:
                print(f"Thread {name} has nothing left to run.")
                return
            print(f"Resuming {name} at: {', '.join(snapshot.next)}")
            payload = None
        else:
            print(f"Thread {name}")
            payload = {"messages": [HumanMessage(args.question)]}

        started = time.perf_counter()
        async for update in copilot.astream(payload, config, stream_mode="updates"):
            show(update)
        state = (await copilot.aget_state(config)).values
        print("\n" + str(state["messages"][-1].content))
        print(
            f"\n[{state.get('tokens_used', 0)} tokens in this thread, "
            f"{time.perf_counter() - started:.0f} s this run, thread {name}]"
        )


if __name__ == "__main__":
    # psycopg's async driver can't use Windows' default Proactor event loop.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(main(), loop_factory=factory)
