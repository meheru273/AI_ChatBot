"""Metrics count what happened, and never carry personal data."""

from __future__ import annotations

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from prometheus_client import REGISTRY

from app.metrics import MetricsCallback
from tests.auth_utils import signed_in
from tests.sse_utils import collect_sse


def test_tokens_are_counted_per_model():
    labels = {"model": "test-model", "direction": "input"}
    message = AIMessage(
        "hi",
        response_metadata={"model_name": "test-model"},
        usage_metadata={"input_tokens": 70, "output_tokens": 5, "total_tokens": 75},
    )
    MetricsCallback().on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=message)]])
    )
    assert REGISTRY.get_sample_value("banchan_llm_tokens_total", labels) == 70


async def test_a_chat_shows_up_in_metrics_without_its_user(client, monkeypatch):
    from app.api.routes import chat

    monkeypatch.setattr(chat, "recall", lambda *a: "")
    monkeypatch.setattr(chat, "publish_exchange", lambda *a: None)
    body = {
        "messages": [{"role": "user", "content": "hello"}],
        "thread_id": "t1",
    }
    who = signed_in("mina-secret")
    http, _ = client
    async with http:
        async with http.stream(
            "POST", "/chat/stream", json=body, headers=who
        ) as response:
            await collect_sse(response)
        text = (await http.get("/metrics")).text
    assert 'banchan_turn_seconds_count{outcome="ok",role="member"}' in text
    assert "mina-secret" not in text
