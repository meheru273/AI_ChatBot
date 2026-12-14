"""Experiment: our harness against deepagents, on the same tasks and model.

    $env:PYTHONPATH = "services/api"          # PowerShell, from the repo root
    uv run python experiments/harness-comparison/run.py

Both get the same model (gpt-oss-20b on Groq, so the run doesn't spend the
production model's daily tokens), the same domain tools, the same prompts and
the same two subagents. Each is used as designed: ours binds a few tools and
discovers the rest; deepagents binds every tool it is given.
Not equal: ours has read_skill and the skills index; deepagents gets no skills.

Two tasks with checkable outcomes:
- friday: compare 4 December across branches. Correct if the answer gives the
  busiest and quietest branches' orders (232 and 112) or revenue (4,160 and
  2,141).
- reorder: draft purchase orders for what Uxbridge has below par. Correct if
  drafts exist afterwards for exactly its two shortfalls, gochujang and rice
  cakes. Purchase orders are cleared before and after each run.

Needs the core profile (Postgres, Mongo). Costs roughly 100-200k tokens on
gpt-oss-20b, paced by Groq's 8k tokens/minute limit: expect 20-40 minutes.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

from deepagents import create_deep_agent
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import HumanMessage
from langchain_groq import ChatGroq

from app.config import get_settings
from app.copilot.agent import build_copilot
from app.copilot.prompts import ANALYST, PROMPT, RESEARCHER
from app.db.mongo import init_mongo
from app.db.postgres import run_query
from app.tools import registry

HERE = Path(__file__).parent
MODEL = "openai/gpt-oss-20b"
TODAY = "Monday 07 December 2026"

TASKS = {
    "friday": "Compare sales on Friday 4 December across our three branches. Which "
    "branch was busiest and which quietest, by how much, and which dishes drove "
    "the gap?",
    "reorder": "What is below par at Uxbridge? Draft purchase orders to bring each "
    "item back above par.",
}


def chat() -> ChatGroq:
    # Retries with backoff ride out the 8k tokens/minute limit instead of failing.
    s = get_settings()
    return ChatGroq(api_key=s.groq_api_key, model=MODEL, temperature=0, max_retries=10)


class OneModel:
    """Our harness takes anything with bind_tools; this is a chain of one."""

    def bind_tools(self, tools):
        return chat().bind_tools(tools)


def tools(*names):
    by_name = {e.tool.name: e.tool for e in registry()}
    return [by_name[n] for n in names]


def deep_agent():
    return create_deep_agent(
        model=chat(),
        tools=tools("sales_report", "check_stock", "create_purchase_order", "find_dishes"),
        system_prompt=PROMPT.format(today=TODAY),
        subagents=[
            {
                "name": "analyst",
                "description": "Sales and stock figures.",
                "system_prompt": ANALYST.format(today=TODAY),
                "tools": tools("sales_report", "check_stock"),
            },
            {
                "name": "researcher",
                "description": "Our documents: policies, menu descriptions, specs.",
                "system_prompt": RESEARCHER,
                "tools": tools("search_knowledge"),
            },
        ],
    )


def correct(task: str, answer: str) -> bool:
    if task == "friday":
        flat = answer.replace(",", "")
        return ("232" in flat and "112" in flat) or ("4160" in flat and "2141" in flat)
    drafted = run_query(
        "SELECT i.id FROM purchase_orders p JOIN branches b ON b.id = p.branch_id "
        "JOIN ingredients i ON i.id = p.ingredient_id WHERE b.name = 'Uxbridge'"
    )
    return sorted(r[0] for r in drafted) == ["gochujang", "rice-cakes"]


class Meter(UsageMetadataCallbackHandler):
    """Token usage of every model call in a run, subagents included."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def on_llm_end(self, response, **kwargs) -> None:
        super().on_llm_end(response, **kwargs)
        self.calls += 1


async def run(harness: str, task: str) -> dict:
    run_query("DELETE FROM purchase_orders")
    agent = build_copilot(model=OneModel()) if harness == "ours" else deep_agent()
    meter = Meter()
    config = {"callbacks": [meter], "recursion_limit": 150}
    started = time.perf_counter()
    try:
        state = await agent.ainvoke({"messages": [HumanMessage(TASKS[task])]}, config)
        answer, error = str(state["messages"][-1].content), None
    except Exception as exc:  # noqa: BLE001 - a failed run is a result too
        answer, error = "", f"{type(exc).__name__}: {str(exc)[:200]}"
    seconds = time.perf_counter() - started
    ok = error is None and correct(task, answer)
    run_query("DELETE FROM purchase_orders")
    usage = meter.usage_metadata.get(MODEL, {})
    return {
        "harness": harness,
        "task": task,
        "correct": ok,
        "tokens": usage.get("total_tokens", 0),
        "input_tokens": usage.get("input_tokens", 0),
        "model_calls": meter.calls,
        "seconds": round(seconds),
        "error": error,
        "answer": answer,
    }


async def main() -> None:
    await init_mongo()
    rows = []
    for task in TASKS:
        for harness in ("ours", "deepagents"):
            row = await run(harness, task)
            rows.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "answer"}))
            await asyncio.sleep(60)  # let the per-minute token window clear
    (HERE / "raw.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")

    print("\n| task | harness | correct | tokens | model calls | seconds |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print(
            f"| {r['task']} | {r['harness']} | {'yes' if r['correct'] else 'no'} | "
            f"{r['tokens']} | {r['model_calls']} | {r['seconds']} |"
        )


if __name__ == "__main__":
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(main(), loop_factory=factory)
