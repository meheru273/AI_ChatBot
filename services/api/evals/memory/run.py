"""Memory eval: multi-session guests, questions about them, four ways to remember.

    cd services/api
    uv run python -m evals.memory.run          # short histories
    uv run python -m evals.memory.run --long   # plus 8 forgettable chats per guest
    uv run python -m evals.memory.run --long --answer qwen/qwen3.8-27b
                                               # a run stopped after consolidating:
                                               # only answer, with this model

Each guest's past sessions go through the real consolidator (a model call per
session), then every question is answered from each variant's context by the
same model at temperature 0. Answers are checked by phrase, so no judge model
is involved. Needs Postgres, Groq and Jina; 60k to 100k tokens on the small model.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import groq
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from app.config import get_settings
from app.db.postgres import run_query, transaction
from app.harness.tokens import count
from app.memory import store
from app.memory.consolidate import consolidate, store_turns
from evals.memory.variants import FullHistory, NoMemory, PlainRetrieval, TypedMemory

HERE = Path(__file__).parent
OUT = HERE.parents[3] / "experiments" / "memory"

PROMPT = """You answer a restaurant colleague's question about a guest, using only the notes below. Today is {today}. Answer in one short sentence. If the notes don't say, answer exactly: I don't know.

Notes about the guest:
{context}"""

DONT_KNOW = re.compile(
    r"don.t know|do not know|not (mentioned|stated|recorded)|no record"
)


def _lines(name: str) -> list[dict]:
    return [json.loads(x) for x in (HERE / name).read_text("utf-8").splitlines()]


def load_guests(long: bool = False) -> list[dict]:
    guests = _lines("dialogues.jsonl")
    if long:
        for guest in guests:
            guest["sessions"] += _lines("fillers.jsonl")
            guest["sessions"].sort(key=lambda s: -s["days_ago"])
    return guests


def correct(question: dict, answer: str) -> bool:
    """Phrases match at word starts, so "no" doesn't match "know".

    Not knowing is right only where the question says so ("IDK").
    """
    text = answer.lower().replace("\u2019", "'")
    if DONT_KNOW.search(text):
        return "IDK" in question["any_of"]

    def says(phrase: str) -> bool:
        return bool(re.search(rf"\b{re.escape(phrase.strip())}", text))

    return any(says(p) for p in question["any_of"]) and not any(
        says(p) for p in question["none_of"]
    )


def forget(guests: list[dict]) -> None:
    for guest in guests:
        user = f"eval-{guest['guest']}"
        with transaction() as conn:
            store.erase_user(conn, user)
        # Not a real erasure: allow the next run to load the same guest.
        run_query(
            "DELETE FROM memory_erasures WHERE user_hash = %(h)s",
            {"h": store.user_hash(user)},
        )


async def load(guest: dict, now: datetime) -> None:
    """Play the guest's sessions through the consolidator, oldest first."""
    user = f"eval-{guest['guest']}"
    for n, session in enumerate(guest["sessions"]):
        at = now - timedelta(days=session["days_ago"])
        thread = f"{user}-{n}"
        store_turns(
            [
                {
                    **turn,
                    "turn_id": uuid.uuid4(),
                    "user_id": user,
                    "thread_id": thread,
                    "created_at": at + timedelta(seconds=i),
                }
                for i, turn in enumerate(session["turns"])
            ]
        )
        while True:
            try:
                print(f"  {thread}: {await consolidate(thread)}")
                break
            except groq.APIError as exc:  # as the worker does: wait, try again
                print(f"  {thread} failed, retrying: {str(exc)[:80]}")
                await asyncio.sleep(30)
        await asyncio.sleep(8)  # about 1k tokens a call, under 8k a minute


async def ask(llm: ChatGroq, messages: list) -> str:
    """The free quota refills by the minute: wait for it rather than lose the run."""
    while True:
        try:
            return str((await llm.ainvoke(messages)).content)
        except groq.RateLimitError as exc:
            print(f"  waiting for quota: {str(exc)[-160:-100]}", flush=True)
            await asyncio.sleep(120)


async def main(long: bool, answer_model: str | None) -> None:
    settings = get_settings()
    llm = ChatGroq(
        api_key=settings.groq_api_key,
        model=answer_model or settings.groq_small_model,
        temperature=0,
        max_retries=2,
    )
    now = datetime.now(UTC)
    guests = load_guests(long)
    if answer_model is None:
        forget(guests)
        print("consolidating")
        for guest in guests:
            await load(guest, now)

    rows = []
    for variant in (NoMemory(), PlainRetrieval(), TypedMemory(), FullHistory()):
        for guest in guests:
            for question in guest["questions"]:
                started = time.perf_counter()
                context = variant.context(guest, question["q"], now)
                seconds = time.perf_counter() - started
                prompt = PROMPT.format(today=f"{now:%d %B %Y}", context=context or "none")
                answer = await ask(
                    llm, [SystemMessage(prompt), HumanMessage(question["q"])]
                )
                ok = correct(question, answer)
                rows.append(
                    {
                        "variant": variant.name,
                        "guest": guest["guest"],
                        **question,
                        "answer": answer,
                        "correct": ok,
                        "context_tokens": count(context),
                        "recall_ms": round(seconds * 1000),
                    }
                )
                if not ok:
                    print(
                        f"  MISS {variant.name} | {guest['guest']} | {question['q']} "
                        f"-> {answer}"
                    )
                await asyncio.sleep(4)
    stored = [
        {"user": u, "attribute": a, "value": v, "ended": bool(t), "statement": s}
        for u, a, v, t, s in run_query(
            "SELECT user_id, attribute, value, valid_to, statement FROM memory_facts "
            "WHERE user_id LIKE 'eval-%%' AND superseded_at IS NULL "
            "ORDER BY user_id, valid_from",
            {},
        )
    ]
    OUT.mkdir(exist_ok=True)
    (OUT / ("raw_long.json" if long else "raw.json")).write_text(
        json.dumps({"answers": rows, "facts": stored}, indent=1, ensure_ascii=False),
        encoding="utf-8",
    )
    forget(guests)
    report(rows)


def report(rows: list[dict]) -> None:
    by = defaultdict(list)
    for row in rows:
        by[row["variant"]].append(row)
    types = list(dict.fromkeys(r["type"] for r in rows))
    print("\n| variant | correct | " + " | ".join(types) + " | context tokens |")
    print("|---" * (len(types) + 3) + "|")
    for name, mine in by.items():
        cells = []
        for kind in types:
            of_kind = [r["correct"] for r in mine if r["type"] == kind]
            cells.append(f"{sum(of_kind)}/{len(of_kind)}")
        tokens = sum(r["context_tokens"] for r in mine) / len(mine)
        total = f"{sum(r['correct'] for r in mine)}/{len(mine)}"
        print(f"| {name} | {total} | " + " | ".join(cells) + f" | {tokens:.0f} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m evals.memory.run")
    parser.add_argument("--long", action="store_true")
    parser.add_argument("--answer", metavar="MODEL")
    args = parser.parse_args()
    asyncio.run(main(args.long, args.answer))
