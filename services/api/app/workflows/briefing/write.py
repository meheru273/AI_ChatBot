"""Write the briefing, check its figures, and rewrite it if they don't hold up.

This is the evaluator-optimizer pattern with code as the evaluator. Every number
in the text must be in the data; code checks that exactly, for free. A judge
model would cost a call and could miss one.
"""

from __future__ import annotations

import logging
import re
from datetime import date

from app.agent.llm import ModelChain, get_llm
from app.workflows.briefing.data import gather

logger = logging.getLogger(__name__)

REWRITES = 2

PROMPT = """Write the morning briefing for Banchan's managers about {day}, in at most 130 words of plain text.

Start with the one thing that most needs attention today. Then sales (per branch, and against the day before), then stock to reorder, then decisions waiting. Be concrete and calm. No greeting, no headings, no advice the data doesn't support.

Copy figures exactly as they appear in the data. Say "the day before", never "yesterday". Don't compute new figures: no percentages, differences or totals that aren't already there. If a section has no data, say so in a few words."""

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in _NUMBER.findall(text)}


def unsupported_numbers(text: str, data: str, day: date) -> set[float]:
    """Figures in the text that are nowhere in the data or the date."""
    return _numbers(text) - _numbers(data) - _numbers(f"{day:%d %m %Y}") - {1.0, 2.0, 3.0}


async def write_briefing(day: date, model: ModelChain | None = None) -> str:
    sections = await gather(day)
    data = "\n\n".join(f"## {title}\n{body}" for title, body in sections.items())
    llm = (model or get_llm()).bind_tools([])
    messages = [("system", PROMPT.format(day=f"{day:%A %d %B %Y}")), ("user", data)]

    for _ in range(REWRITES + 1):
        reply = await llm.ainvoke(messages)
        text = str(reply.content)
        wrong = unsupported_numbers(text, data, day)
        if text and not wrong:
            return text
        logger.warning("briefing cites figures not in the data: %s", sorted(wrong))
        problem = ", ".join(f"{n:g}" for n in sorted(wrong)) or "the text was empty"
        messages += [
            reply,
            ("user", f"Not in the data: {problem}. Rewrite without them."),
        ]
    # A plain listing is duller than a wrong figure, and safer.
    return f"Briefing for {day:%A %d %B} (figures only):\n\n{data}"
