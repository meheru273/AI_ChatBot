"""Chat models: Groq, with a fallback chain across Groq's free models (D6).

Every free tier is capped (gpt-oss-120b: 8k tokens a minute), so one model
would throttle anything longer than a short chat. When the primary model is
rate-limited or down, the same call is retried on the next model in
GROQ_FALLBACK_MODELS. Only capacity errors fall back: a bad request would fail
the same way on every model, and a malformed tool call is resampled by the
agent node instead.
"""

from __future__ import annotations

import logging
from functools import lru_cache

import groq
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_groq import ChatGroq
from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)

FALLBACK_ON = (groq.RateLimitError, groq.InternalServerError, groq.APIConnectionError)


# The model sometimes writes JSON that fails Groq's own schema check. Like a
# malformed tool call, the next sample is nearly always fine.
RESAMPLE_ON = (groq.BadRequestError, OutputParserException)
SAMPLES = 3


def _chat(model: str, streaming: bool = True) -> ChatGroq:
    settings = get_settings()
    # streaming=True makes token-level SSE possible; without it Groq returns
    # the completion in one piece and the stream degrades to one large event.
    return ChatGroq(
        api_key=settings.groq_api_key,
        model=model,
        temperature=settings.llm_temperature,
        streaming=streaming,
        max_retries=0,  # fall back at once instead of waiting out the limit
    )


class ModelChain:
    """The primary model plus its fallbacks, bound to the same tools."""

    def __init__(self, models: list[str]) -> None:
        self.models = models

    def bind_tools(self, tools: list[BaseTool]) -> Runnable:
        return _with_fallbacks([_chat(m).bind_tools(tools) for m in self.models])

    def structured(self, schema: type[BaseModel]) -> Runnable:
        """Answers as an instance of `schema`, checked by the provider.

        A model that keeps failing on one input hands over to the next one.
        """
        return _with_fallbacks(
            [
                _chat(m, streaming=False)
                .with_structured_output(schema, method="json_schema", strict=True)
                .with_retry(
                    retry_if_exception_type=RESAMPLE_ON,
                    stop_after_attempt=SAMPLES,
                    wait_exponential_jitter=False,
                )
                for m in self.models
            ],
            FALLBACK_ON + RESAMPLE_ON,
        )


def _with_fallbacks(models: list[Runnable], on: tuple = FALLBACK_ON) -> Runnable:
    primary, *fallbacks = models
    if not fallbacks:
        return primary
    return primary.with_fallbacks(fallbacks, exceptions_to_handle=on)


@lru_cache
def get_llm() -> ModelChain:
    settings = get_settings()
    models = [settings.groq_model, *settings.groq_fallback_models]
    logger.info("Model chain: %s", " -> ".join(models))
    return ModelChain(models)


def small_llm() -> ModelChain:
    """For housekeeping (memory extraction), so it spends the small model's
    quota first. The fallback must support strict JSON schemas: gpt-oss does."""
    settings = get_settings()
    return ModelChain([settings.groq_small_model, settings.groq_model])
