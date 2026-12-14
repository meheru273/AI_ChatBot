"""Chat endpoints.

Two shapes over the same agent:

* `POST /chat`        — buffered, returns one JSON body. Simple clients, tests.
* `POST /chat/stream` — Server-Sent Events, token by token, plus tool activity.

## SSE event protocol

    event: token       data: {"content": "..."}      incremental model output
    event: tool_start  data: {"tool": "find_dishes"} a tool began
    event: tool_end    data: {"tool": "find_dishes"} a tool returned
    event: done        data: {"content": "..."}      full answer, terminal
    event: error       data: {"message": "..."}      failure, terminal

`error` exists because the HTTP status is committed the moment the stream
opens. A failure after that point cannot become a 500, so it has to be
reported inside the stream or the client hangs waiting for `done`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from langgraph.graph.state import CompiledStateGraph
from sse_starlette.sse import EventSourceResponse

from app.agent.graph import build_agent_graph, get_run_config
from app.agent.state import to_langchain_messages
from app.api.schemas import ChatRequest, ChatResponse
from app.config import get_settings
from app.memory.recall import recall
from app.memory.turns import publish_exchange
from app.metrics import TURN_SECONDS
from app.security.dependencies import limit_chat
from app.security.principal import Principal, current_principal

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"], dependencies=[Depends(limit_chat)])

EVENT_TOKEN = "token"
EVENT_TOOL_START = "tool_start"
EVENT_TOOL_END = "tool_end"
EVENT_DONE = "done"
EVENT_ERROR = "error"


def classify_error(exc: Exception) -> tuple[int, str]:
    """Map an agent failure onto a status and a message worth showing a user.

    Rate limiting is common on Groq's free tier — the token-per-minute budget
    is easily reached once web content joins the prompt — and it is transient,
    so it earns a distinct, actionable message rather than a generic failure.
    """
    text = str(exc).lower()

    if "rate_limit" in text or "rate limit" in text or "429" in text:
        return 429, (
            "I'm briefly over my rate limit. Give me a few seconds and ask again."
        )
    if "model_decommissioned" in text or "does not exist" in text:
        return 503, "The language model is unavailable. Please try again later."
    if "invalid api key" in text or "401" in text:
        return 503, "The assistant is misconfigured and cannot answer right now."

    return 500, "Something went wrong while answering. Please try again."


def _prepare(request: ChatRequest) -> list:
    if request.last_user_message() is None:
        raise HTTPException(status_code=422, detail="No user message in request")

    messages = to_langchain_messages(request.messages)
    if not messages:
        raise HTTPException(status_code=422, detail="No usable messages in request")
    return messages


async def _start(request: ChatRequest) -> tuple[CompiledStateGraph, dict, dict]:
    """The graph, input and config for this turn.

    The caller's role picks the agent. A member also gets what we remember
    about them; if memory is down they still get an answer, a forgetful one.
    """
    state = {"messages": _prepare(request)}
    member = _member()
    if member is None:
        return build_agent_graph(_role()), state, get_run_config()

    try:
        state["memory"] = await asyncio.to_thread(
            recall, member.user_id, request.last_user_message()
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Memory unavailable for this turn: %s", exc)
    return build_agent_graph("member"), state, get_run_config()


def _role() -> str:
    principal = current_principal()
    return principal.role if principal else "customer"


def _member() -> Principal | None:
    """The caller, if we may remember them."""
    if _role() == "member" and get_settings().memory_enabled:
        return current_principal()
    return None


class _Turn:
    """Times one answer for the metrics."""

    def __init__(self) -> None:
        self._role = _role()
        self._started = time.perf_counter()

    def end(self, outcome: str) -> None:
        seconds = time.perf_counter() - self._started
        TURN_SECONDS.labels(self._role, outcome).observe(seconds)


async def _finish(request: ChatRequest, answer: str) -> None:
    """Hand the exchange to the memory consolidator, through Kafka.

    The thread id is the client's, so it is prefixed with the verified user:
    nobody can add turns to someone else's conversation.
    """
    member = _member()
    if member and request.thread_id:
        await asyncio.to_thread(
            publish_exchange,
            member.user_id,
            f"{member.user_id}:{request.thread_id}",
            request.last_user_message(),
            answer,
        )


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    """Buffered chat — runs the agent to completion and returns the answer."""
    graph, state, config = await _start(request)
    turn = _Turn()

    try:
        result = await graph.ainvoke(state, config=config)
    except Exception as exc:
        logger.exception("Agent invocation failed")
        turn.end("error")
        status, message = classify_error(exc)
        raise HTTPException(status_code=status, detail=message) from exc

    final = result["messages"][-1]
    content = getattr(final, "content", None)
    if not content:
        raise HTTPException(status_code=500, detail="Agent produced no response")

    turn.end("ok")
    await _finish(request, str(content))
    return ChatResponse(response=str(content))


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest, http_request: Request) -> EventSourceResponse:
    """Streaming chat over SSE."""
    graph, state, config = await _start(request)
    turn = _Turn()

    async def event_generator() -> AsyncIterator[dict]:
        collected: list[str] = []

        try:
            stream = graph.astream_events(state, config=config, version="v2")

            async for event in stream:
                # Stop doing work the moment the browser goes away — otherwise
                # an abandoned tab keeps burning LLM and database calls.
                if await http_request.is_disconnected():
                    logger.info("Client disconnected; abandoning stream")
                    return

                kind = event["event"]

                if kind == "on_chat_model_stream":
                    chunk = event["data"]["chunk"]
                    text = getattr(chunk, "content", "")
                    if text:
                        collected.append(text)
                        yield {
                            "event": EVENT_TOKEN,
                            "data": json.dumps({"content": text}),
                        }

                elif kind == "on_tool_start":
                    yield {
                        "event": EVENT_TOOL_START,
                        "data": json.dumps({"tool": event.get("name", "")}),
                    }

                elif kind == "on_tool_end":
                    yield {
                        "event": EVENT_TOOL_END,
                        "data": json.dumps({"tool": event.get("name", "")}),
                    }

            turn.end("ok")
            answer = "".join(collected)
            yield {"event": EVENT_DONE, "data": json.dumps({"content": answer})}
            if answer:
                await _finish(request, answer)

        except asyncio.CancelledError:
            # Normal on disconnect; re-raise so the server can unwind cleanly.
            logger.info("Stream cancelled")
            raise

        except Exception as exc:  # noqa: BLE001 - must surface inside the stream
            logger.exception("Streaming agent failed")
            turn.end("error")
            _, message = classify_error(exc)
            yield {
                "event": EVENT_ERROR,
                "data": json.dumps({"message": message}),
            }

    return EventSourceResponse(
        event_generator(),
        headers={
            # Nginx and several PaaS proxies buffer responses by default, which
            # holds tokens back until the stream ends and defeats the point.
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
        },
    )
