"""The briefing never states a figure that isn't in its data."""

from __future__ import annotations

from datetime import date

from langchain_core.messages import AIMessage

from app.workflows.briefing import write
from app.workflows.briefing.write import unsupported_numbers, write_briefing

DAY = date(2026, 12, 5)
DATA = "• Uxbridge: 232 orders, £4,160.50"


class Scripted:
    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.prompts = []

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        self.prompts.append(messages)
        return AIMessage(self.texts.pop(0))


def test_numbers_match_whatever_their_formatting():
    assert (
        unsupported_numbers("Uxbridge took £4160.50 on 5 December.", DATA, DAY) == set()
    )
    assert unsupported_numbers("Sales rose 14%.", DATA, DAY) == {14.0}


async def test_an_invented_figure_is_sent_back_for_a_rewrite(monkeypatch):
    async def gather(day):
        return {"Sales": DATA}

    monkeypatch.setattr(write, "gather", gather)
    model = Scripted("Uxbridge grew 14%.", "Uxbridge took 232 orders.")
    assert await write_briefing(DAY, model) == "Uxbridge took 232 orders."
    assert "14" in model.prompts[1][-1][1]


async def test_a_model_that_keeps_inventing_gets_replaced_by_the_data(monkeypatch):
    async def gather(day):
        return {"Sales": DATA}

    monkeypatch.setattr(write, "gather", gather)
    text = await write_briefing(DAY, Scripted(*["Up 14%."] * 3))
    assert "14%" not in text and DATA in text
