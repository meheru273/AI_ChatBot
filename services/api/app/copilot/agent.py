"""The manager copilot: a deep agent on our harness (phase 5).

It plans, delegates data gathering to two subagents, keeps findings in its
workspace, loads action tools (purchase orders, the menu) only when it needs
them, and runs inside a token budget. With a checkpointer, every step is
saved, so a killed run resumes where it stopped.
"""

from __future__ import annotations

from datetime import date

from langgraph.types import Checkpointer

from app.agent.llm import ModelChain, get_llm
from app.config import get_settings
from app.copilot.prompts import ANALYST, PROMPT, RESEARCHER
from app.harness import (
    Compaction,
    Filesystem,
    Offloading,
    Planning,
    Procedures,
    Skills,
    SubAgent,
    Subagents,
    build_harness,
)
from app.tools import discoverable_tools, registry
from app.tools.discovery import FindToolsTool

TOKEN_BUDGET = 60_000  # a quarter of a free day on gpt-oss-120b


def _tools(*names: str):
    by_name = {e.tool.name: e.tool for e in registry()}
    return tuple(by_name[n] for n in names if n in by_name)


def build_copilot(
    checkpointer: Checkpointer = None, token_budget: int = TOKEN_BUDGET, model=None
):
    """`model` defaults to the fallback chain; the harness comparison passes one."""
    settings = get_settings()
    model = model or get_llm()
    today = date.today().strftime("%A %d %B %Y")
    subagents = [
        SubAgent(
            "analyst",
            "Sales and stock figures: runs sales reports and stock checks and "
            "returns the numbers that answer a question.",
            ANALYST.format(today=today),
            _tools("sales_report", "check_stock"),
        ),
        SubAgent(
            "researcher",
            "Documents: our policies, menu descriptions, supplier spec sheets, "
            "and the web for general knowledge.",
            RESEARCHER,
            _tools("search_knowledge", "web_search", "read_webpage"),
        ),
    ]
    catalogue = discoverable_tools("manager")
    return build_harness(
        model=model,
        prompt=PROMPT.format(today=today),
        tools=[FindToolsTool(catalogue=lambda: catalogue)],
        discoverable=catalogue,
        middleware=[
            Planning(),
            Filesystem(),
            Offloading(),
            Subagents(model, subagents),
            Compaction(ModelChain([settings.groq_small_model])),
            Skills(),
            Procedures(),
        ],
        token_budget=token_budget,
        checkpointer=checkpointer,
        name="copilot",
    )
