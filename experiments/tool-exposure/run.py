"""Experiment: what does binding every tool cost, against discovering them?

    $env:PYTHONPATH = "services/api"          # PowerShell, from the repo root
    uv run python experiments/tool-exposure/run.py

Counts the prompt tokens the manager's tool schemas add to every model call,
with tiktoken's o200k_base (the gpt-oss tokenizer family; Groq's own count
adds a little chat-template overhead on top). No API calls.
"""

from __future__ import annotations

import json

import tiktoken
from langchain_core.utils.function_calling import convert_to_openai_tool

from app.tools import core_tools, tools_for

encoding = tiktoken.get_encoding("o200k_base")


def tokens(tools) -> int:
    return sum(len(encoding.encode(json.dumps(convert_to_openai_tool(t)))) for t in tools)


everything = [t for t in tools_for("manager") if t.name != "find_tools"]
core = list(core_tools("manager"))
print("| manager binds | tools | schema tokens per call |")
print("|---|---|---|")
print(f"| every tool | {len(everything)} | {tokens(everything)} |")
print(f"| core + find_tools | {len(core)} | {tokens(core)} |")
print("\nPer tool:")
for t in sorted(tools_for("manager"), key=lambda t: -tokens([t])):
    print(f"  {t.name:24} {tokens([t]):4}")
