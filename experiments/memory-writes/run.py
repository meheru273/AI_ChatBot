"""Experiment: which facts does the hot path catch, and what does it cost the turn?

    $env:PYTHONPATH = "services/api"          # PowerShell, from the repo root
    uv run python experiments/memory-writes/run.py

Replays the memory eval's conversations one user message at a time to the chat
model with only `remember` bound (the hot path), and compares what it saved
with the guests' gold facts. The background side is the consolidator's output,
saved by `python -m evals.memory.run` in experiments/memory/raw.json: run that
first. About 25k tokens on gpt-oss-120b.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from pathlib import Path

import groq
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from app.agent.prompts import MEMBER_PROMPT, SYSTEM_PROMPT
from app.config import get_settings
from app.tools.memory import RememberTool
from evals.memory.run import load_guests

HERE = Path(__file__).parent
BACKGROUND = HERE.parent / "memory" / "raw.json"
# Only the remembering rules: the routing rules would cost 1,900 tokens a turn.
PROMPT = "You are a restaurant's assistant.\n" + MEMBER_PROMPT.removeprefix(SYSTEM_PROMPT)


def found(gold: list[str], saved: list[dict]) -> bool:
    """Same attribute, and the gold word appears in the value or the statement.

    An ended fact counts: it was caught, then corrected.
    """
    attribute, word = gold
    word = "coriander" if word == "cilantro" else word.rstrip("s")
    return any(
        (f["attribute"] == attribute or "other" in (attribute, f["attribute"]))
        and word in f"{f['value']} {f['statement']}".lower()
        for f in saved
    )


async def answer(llm, messages: list) -> AIMessage:
    while True:
        try:
            return await llm.ainvoke(messages)
        except groq.RateLimitError:  # the free quota refills by the minute
            await asyncio.sleep(60)


async def hot_path(llm, guest: dict) -> tuple[list[dict], list[float]]:
    saved, extra_seconds = [], []
    for session in guest["sessions"]:
        messages = [SystemMessage(PROMPT)]
        for turn in session["turns"]:
            if turn["role"] == "assistant":
                messages.append(AIMessage(turn["content"]))
                continue
            messages.append(HumanMessage(turn["content"]))
            started = time.perf_counter()
            reply = await answer(llm, messages)
            if reply.tool_calls:
                extra_seconds.append(time.perf_counter() - started)
                saved += [c["args"] for c in reply.tool_calls]
            await asyncio.sleep(6)
    return saved, extra_seconds


async def main() -> None:
    settings = get_settings()
    llm = ChatGroq(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        temperature=0,
        max_retries=0,
    ).bind_tools([RememberTool()])
    background = json.loads(BACKGROUND.read_text("utf-8"))["facts"]

    rows, seconds = [], []
    for guest in load_guests():
        hot, extra = await hot_path(llm, guest)
        seconds += extra
        mine = [f for f in background if f["user"] == f"eval-{guest['guest']}"]
        for gold in guest["facts"]:
            row = {
                "guest": guest["guest"],
                "fact": ": ".join(gold),
                "hot_path": found(gold, hot),
                "background": found(gold, mine),
            }
            rows.append(row)
            print(row)
        print(f"  hot path saved: {[(f['attribute'], f['value'], f['ended']) for f in hot]}")
    (HERE / "raw.json").write_text(
        json.dumps({"rows": rows, "hot_seconds": seconds}, indent=1), "utf-8"
    )
    for path in ("hot_path", "background"):
        print(f"{path}: {sum(r[path] for r in rows)}/{len(rows)} gold facts")
    # The median: waits for the free quota are in here too.
    print(f"{len(seconds)} turns paid {statistics.median(seconds):.2f} s (median) extra")


if __name__ == "__main__":
    asyncio.run(main())
