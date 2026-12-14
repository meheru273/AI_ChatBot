"""Record real model answers once; replay them for free.

Each answer is stored under a hash of everything the model saw: its name, the
tool schemas, the system prompt and the conversation. CI has no API key, and
needs none while nothing the model sees has changed. Change a prompt, a tool
description or a tool's output and the hash changes too: replay fails until the
evals are recorded again, against the real model, and still pass.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import groq
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from app.agent.llm import ModelChain


class CassetteMiss(Exception):
    """The model would see something it has not been recorded answering."""


def _seen(message: BaseMessage) -> list:
    calls = [[c["name"], c["args"]] for c in getattr(message, "tool_calls", None) or []]
    return [message.type, message.content, calls]


class Cassette:
    """Stands in for a ModelChain. `live` is None when replaying."""

    def __init__(self, path: Path, model_name: str, record: bool) -> None:
        self.path, self.model_name = path, model_name
        self.live = ModelChain([model_name]) if record else None
        lines = path.read_text("utf-8").splitlines() if path.exists() else []
        self.tape = {row["key"]: row for row in map(json.loads, lines)}
        self.used: dict[str, dict] = {}

    def bind_tools(self, tools) -> _Bound:
        return _Bound(self, tools)

    def save(self, rows: dict[str, dict]) -> None:
        rows = sorted(rows.values(), key=lambda r: r["key"])
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        self.path.write_bytes(text.encode("utf-8"))


class _Bound:
    def __init__(self, cassette: Cassette, tools) -> None:
        self._cassette = cassette
        self._schemas = [convert_to_openai_tool(t) for t in tools]
        self._live = cassette.live.bind_tools(tools) if cassette.live else None

    async def ainvoke(self, messages: list[BaseMessage]) -> AIMessage:
        deck = self._cassette
        seen = [deck.model_name, self._schemas, [_seen(m) for m in messages]]
        text = json.dumps(seen, sort_keys=True, ensure_ascii=False)
        key = hashlib.sha256(text.encode()).hexdigest()[:24]
        if key not in deck.tape:
            if self._live is None:
                raise CassetteMiss(
                    f"no recorded answer for: {messages[-1].content!r:.80}"
                )
            deck.tape[key] = {"key": key, **await self._ask(messages)}
            deck.save(deck.tape)  # a stopped recording continues where it was
        row = deck.used[key] = deck.tape[key]
        return AIMessage(
            content=row["content"],
            tool_calls=row["tool_calls"],
            usage_metadata=row["usage"],
        )

    async def _ask(self, messages: list[BaseMessage]) -> dict:
        while True:
            try:
                reply = await self._live.ainvoke(messages)
                break
            except groq.RateLimitError:
                await asyncio.sleep(20)
        usage = reply.usage_metadata or {}
        keys = ("input_tokens", "output_tokens", "total_tokens")
        return {
            "content": str(reply.content),
            "tool_calls": [
                {"name": c["name"], "args": c["args"], "id": c["id"]}
                for c in reply.tool_calls
            ],
            "usage": {k: usage.get(k, 0) for k in keys},
        }
