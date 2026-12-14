"""Token counting for context decisions (compaction, offloading).

o200k_base is the gpt-oss tokenizer family. Groq's own count adds a little
chat-template overhead, so treat these as estimates: good enough to decide
when to compact, not for billing.
"""

from __future__ import annotations

from functools import lru_cache

import tiktoken
from langchain_core.messages import BaseMessage


@lru_cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("o200k_base")


def count(text: str) -> int:
    return len(_encoding().encode(text))


def count_messages(messages: list[BaseMessage]) -> int:
    return sum(
        count(str(m.content)) + count(str(getattr(m, "tool_calls", ""))) for m in messages
    )
