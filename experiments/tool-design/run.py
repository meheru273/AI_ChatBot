"""Experiment: does rewriting the menu tools against the checklist route better?

    $env:PYTHONPATH = "services/api"          # PowerShell, from the repo root
    uv run python experiments/tool-design/run.py

Two variants, each a tool set plus the system prompt written for it:
- v2: seven tools, three for the menu (search_menu, filter_menu,
  list_menu_categories); frozen in v2_tools.json before the rewrite.
- v3: five tools, one for the menu (find_dishes); taken from the live registry.

Each of the 24 questions in cases.jsonl goes to the production model once per
variant, with temperature 0. Only the model's first response is read: a case
is routed correctly if it calls at least one tool and every tool it calls is
in the case's allowed list. Nothing is executed, so no database is needed.

    uv run python experiments/tool-design/run.py v3 restaurant,knowledge   # a subset

Costs about 130k Groq tokens for the full run. It paces itself under the 8k tokens/minute
limit, so it takes about 20 minutes.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import groq
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_groq import ChatGroq

from app.agent.prompts import get_system_prompt
from app.config import get_settings
from app.tools import get_tools

HERE = Path(__file__).parent
TOKENS_PER_MINUTE = 7000  # under Groq's 8k, leaving room for the replies


def variants() -> dict[str, dict]:
    v2 = json.loads((HERE / "v2_tools.json").read_text(encoding="utf-8"))
    v3 = {
        "system_prompt": get_system_prompt(),
        "tools": [convert_to_openai_tool(t) for t in get_tools()],
    }
    return {"v2": v2, "v3": v3}


def first_tools(llm, prompt: str, question: str) -> tuple[list[str], int]:
    """Tool names in the model's first response, and the prompt tokens it took."""
    messages = [SystemMessage(prompt), HumanMessage(question)]
    for attempt in range(4):
        try:
            response = llm.invoke(messages)
            names = [call["name"] for call in response.tool_calls]
            return names, response.usage_metadata["input_tokens"]
        except groq.RateLimitError:
            time.sleep(30)
        except groq.BadRequestError as exc:  # malformed tool call: resample
            if "tool_use_failed" not in str(exc) or attempt == 3:
                raise
    raise RuntimeError("still rate-limited after four tries")


def main(only_variant: str | None, only_intents: set[str] | None) -> None:
    cases = [json.loads(line) for line in (HERE / "cases.jsonl").read_text("utf-8").splitlines()]
    if only_intents:
        cases = [c for c in cases if c["intent"] in only_intents]
    settings = get_settings()
    rows = []
    for name, variant in variants().items():
        if only_variant and name != only_variant:
            continue
        llm = ChatGroq(
            api_key=settings.groq_api_key, model=settings.groq_model, temperature=0
        ).bind_tools(variant["tools"])
        for case in cases:
            called, tokens = first_tools(llm, variant["system_prompt"], case["q"])
            ok = bool(called) and set(called) <= set(case[name])
            rows.append({"variant": name, **case, "called": called, "ok": ok, "tokens": tokens})
            print(f"{name} {'ok ' if ok else 'BAD'} {case['q'][:50]:50} -> {called}")
            time.sleep(60 * tokens / TOKENS_PER_MINUTE)

    out = "raw.json" if not (only_variant or only_intents) else "raw_subset.json"
    (HERE / out).write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")

    print("\n| variant | routed correctly | prompt tokens per call |")
    print("|---|---|---|")
    for name in dict.fromkeys(r["variant"] for r in rows):
        mine = [r for r in rows if r["variant"] == name]
        correct = sum(r["ok"] for r in mine)
        tokens = sum(r["tokens"] for r in mine) / len(mine)
        print(f"| {name} | {correct}/{len(mine)} | {tokens:.0f} |")

    by_intent: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for r in rows:
        by_intent[(r["intent"], r["variant"])].append(r["ok"])
    print("\n| intent | v2 | v3 |")
    print("|---|---|---|")
    for intent in dict.fromkeys(c["intent"] for c in cases):
        cells = [f"{sum(ok)}/{len(ok)}" if (ok := by_intent[intent, v]) else "-"
                 for v in ("v2", "v3")]
        print(f"| {intent} | {cells[0]} | {cells[1]} |")


if __name__ == "__main__":
    variant = sys.argv[1] if len(sys.argv) > 1 else None
    intents = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
    main(variant, intents)
