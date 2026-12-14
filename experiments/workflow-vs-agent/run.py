"""Experiment: the daily briefing as a fixed workflow, and as an agent.

    $env:PYTHONPATH = "services/api"          # PowerShell, from the repo root
    uv run python experiments/workflow-vs-agent/run.py

Both write the briefing for Saturday 5 December with the same model
(qwen3.8-27b, which has its own Groq quota), three times each. The workflow is
app/workflows/briefing; the agent is the manager copilot, asked in one sentence
for the same thing. Scored by code against the database: nine facts the
briefing must contain, and figures that appear nowhere in the data.
"""

from __future__ import annotations

import asyncio
import json
import re
import statistics
import sys
import time
from datetime import date
from pathlib import Path

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import HumanMessage
from langchain_groq import ChatGroq

from app.config import get_settings
from app.copilot.agent import build_copilot
from app.db.mongo import init_mongo
from app.workflows.briefing import write
from app.workflows.briefing.data import gather

HERE = Path(__file__).parent
MODEL = "qwen/qwen3.8-27b"
DAY = date(2026, 12, 5)
RUNS = 3
TASK = (
    "Write the morning briefing for Saturday 5 December 2026, at most 130 words: what "
    "needs attention most, orders and revenue per branch compared with the day before, "
    "stock below par at each branch, and how many actions or draft purchase orders are "
    "waiting."
)
# Orders per branch on the day, and every item below par: from the database.
FACTS = [r"223", r"176", r"130", r"3,?772", r"3,?014", r"2,?168"]
STOCK = [r"sesame oil", r"gochujang", r"rice cakes"]


class OneModel:
    """Counts tokens, and waits out the per-minute limit."""

    def __init__(self, meter: UsageMetadataCallbackHandler) -> None:
        self.meter = meter

    def bind_tools(self, tools):
        llm = ChatGroq(
            api_key=get_settings().groq_api_key,
            model=MODEL,
            temperature=0.3,
            max_retries=10,
            callbacks=[self.meter],
        )
        return llm.bind_tools(tools) if tools else llm


def score(text: str, data: str) -> dict:
    found = sum(bool(re.search(p, text, re.I)) for p in FACTS + STOCK)
    invented = write.unsupported_numbers(text, data, DAY)
    return {"facts": found, "invented": sorted(invented), "words": len(text.split())}


async def run(kind: str, data: str) -> dict:
    meter = UsageMetadataCallbackHandler()
    started = time.perf_counter()
    try:
        if kind == "workflow":
            text = await write.write_briefing(DAY, OneModel(meter))
        else:
            graph = build_copilot(model=OneModel(meter))
            state = await graph.ainvoke(
                {"messages": [HumanMessage(TASK)]}, {"recursion_limit": 120}
            )
            text = str(state["messages"][-1].content)
        error = None
    except Exception as exc:  # noqa: BLE001 - a failed run is a result too
        text, error = "", f"{type(exc).__name__}: {str(exc)[:200]}"
    usage = meter.usage_metadata.get(MODEL, {})
    return {
        "kind": kind,
        **score(text, data),
        "tokens": usage.get("total_tokens", 0),
        "seconds": round(time.perf_counter() - started),
        "error": error,
        "text": text,
    }


async def main() -> None:
    await init_mongo()
    data = "\n".join((await gather(DAY)).values())
    rows = []
    for _ in range(RUNS):
        for kind in ("workflow", "agent"):
            row = await run(kind, data)
            rows.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "text"}), flush=True)
            await asyncio.sleep(45)
    (HERE / "raw.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")

    print("\n| | facts (of 9) | runs with an invented figure | tokens | seconds |")
    print("|---|---|---|---|---|")
    for kind in ("workflow", "agent"):
        mine = [r for r in rows if r["kind"] == kind]
        tokens = [r["tokens"] for r in mine]
        print(
            f"| {kind} | {', '.join(str(r['facts']) for r in mine)} "
            f"| {sum(bool(r['invented']) for r in mine)} of {len(mine)} "
            f"| {statistics.mean(tokens):.0f} ({min(tokens)}-{max(tokens)}) "
            f"| {statistics.mean(r['seconds'] for r in mine):.0f} |"
        )


if __name__ == "__main__":
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(main(), loop_factory=factory)
