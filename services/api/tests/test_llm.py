"""The fallback chain (D6): capacity errors move to the next model; other
errors fail at once."""

from __future__ import annotations

import groq
import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.agent import llm as llm_module


def rate_limited(_):
    response = httpx.Response(429, request=httpx.Request("POST", "https://groq.test"))
    raise groq.RateLimitError("rate limited", response=response, body=None)


def bad_request(_):
    response = httpx.Response(400, request=httpx.Request("POST", "https://groq.test"))
    raise groq.BadRequestError("bad request", response=response, body=None)


class FakeChat:
    def __init__(self, behaviour) -> None:
        self.behaviour = behaviour

    def bind_tools(self, tools):
        return RunnableLambda(self.behaviour)


def chain(monkeypatch, behaviours: dict) -> llm_module.ModelChain:
    monkeypatch.setattr(llm_module, "_chat", lambda model: FakeChat(behaviours[model]))
    return llm_module.ModelChain(list(behaviours))


async def test_a_rate_limited_model_falls_back_to_the_next(monkeypatch):
    models = chain(
        monkeypatch,
        {
            "big": rate_limited,
            "medium": lambda _: AIMessage(content="from medium"),
            "small": lambda _: AIMessage(content="from small"),
        },
    )
    result = await models.bind_tools([]).ainvoke("hi")
    assert result.content == "from medium"


async def test_a_bad_request_does_not_fall_back(monkeypatch):
    models = chain(
        monkeypatch,
        {"big": bad_request, "medium": lambda _: AIMessage(content="from medium")},
    )
    with pytest.raises(groq.BadRequestError):
        await models.bind_tools([]).ainvoke("hi")


def test_the_default_chain_is_three_groq_models():
    from app.config import get_settings

    settings = get_settings()
    assert [settings.groq_model, *settings.groq_fallback_models] == [
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
        "openai/gpt-oss-20b",
    ]


async def test_an_invalid_structured_answer_is_sampled_again(monkeypatch):
    answers = [bad_request, lambda _: "valid"]

    class Structured:
        def with_structured_output(self, schema, **kwargs):
            return RunnableLambda(lambda x: answers.pop(0)(x))

    monkeypatch.setattr(llm_module, "_chat", lambda model, streaming: Structured())
    assert await llm_module.ModelChain(["big"]).structured(dict).ainvoke("hi") == "valid"
