"""Prometheus metrics for the API: turns, tokens, tools, and pipeline state.

Traces (LangSmith) explain one conversation; these show the trend across all of
them. No label ever holds a user, a thread or a tenant: label values multiply
the number of time series, and user ids don't belong in a metrics store.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult
from prometheus_client import Counter, Histogram
from prometheus_client.core import REGISTRY, GaugeMetricFamily
from prometheus_client.registry import Collector

logger = logging.getLogger(__name__)

TURN_SECONDS = Histogram(
    "banchan_turn_seconds",
    "Time to answer one chat message",
    ["role", "outcome"],
    buckets=(0.5, 1, 2, 4, 8, 15, 30, 60),
)
TOKENS = Counter("banchan_llm_tokens_total", "Tokens used", ["model", "direction"])
MODEL_CALLS = Counter("banchan_llm_calls_total", "Model calls", ["model", "outcome"])
TOOL_CALLS = Counter("banchan_tool_calls_total", "Tool calls", ["tool", "outcome"])


class MetricsCallback(BaseCallbackHandler):
    """Counts every model and tool call made under a run's config."""

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        message = response.generations[0][0].message
        model = message.response_metadata.get("model_name", "unknown")
        MODEL_CALLS.labels(model, "ok").inc()
        if usage := message.usage_metadata:
            TOKENS.labels(model, "input").inc(usage["input_tokens"])
            TOKENS.labels(model, "output").inc(usage["output_tokens"])

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        # A rate-limited call that falls back to another model lands here too,
        # so this shows how often the primary model is out of quota.
        MODEL_CALLS.labels("unknown", type(error).__name__).inc()

    def on_tool_end(self, output: Any, **kwargs: Any) -> None:
        failed = getattr(output, "status", None) == "error"
        name = getattr(output, "name", None) or kwargs.get("name") or "unknown"
        TOOL_CALLS.labels(name, "error" if failed else "ok").inc()

    def on_tool_error(self, error: BaseException, **kwargs: Any) -> None:
        TOOL_CALLS.labels(kwargs.get("name") or "unknown", "error").inc()


class PipelineCollector(Collector):
    """State read from Postgres when Prometheus scrapes, not kept in memory."""

    QUERIES = {
        "banchan_index_lag_seconds": (
            "Slowest source change to reach the index in the last day",
            "SELECT extract(epoch FROM max(indexed_at - source_changed_at)) "
            "FROM chunks WHERE source_changed_at > now() - interval '1 day'",
        ),
        "banchan_pending_actions": (
            "Agent actions waiting for a person",
            "SELECT count(*) FROM agent_actions WHERE status = 'pending'",
        ),
        "banchan_unconsolidated_turns": (
            "Conversation turns not yet turned into memory",
            "SELECT count(*) FROM conversation_turns WHERE consolidated_at IS NULL",
        ),
    }

    def collect(self):
        from app.db.postgres import run_query

        for name, (help_text, sql) in self.QUERIES.items():
            gauge = GaugeMetricFamily(name, help_text)
            try:
                value = run_query(sql)[0][0]
            except Exception as exc:  # noqa: BLE001 - a scrape must not fail the API
                logger.warning("metric %s unavailable: %s", name, exc)
                return
            if value is not None:
                gauge.add_metric([], float(value))
            yield gauge

    def describe(self):
        return []  # without this, registering would already query the database


def register_pipeline_metrics() -> None:
    if not getattr(register_pipeline_metrics, "done", False):
        REGISTRY.register(PipelineCollector())
        register_pipeline_metrics.done = True
