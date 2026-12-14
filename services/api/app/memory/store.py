"""Memory tables: writing facts bi-temporally, recalling them, erasing a guest.

Functions take an open tenant-scoped connection, so a caller can group several
writes into one transaction (the consolidator must).
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Literal

import psycopg

from app.memory.facts import IMPORTANCE, Fact, StoredFact

Outcome = Literal["new", "updated", "ended", "unchanged", "historical"]

_INSERT = """
INSERT INTO memory_facts (tenant_id, user_id, attribute, value, slot, statement,
                          importance, valid_from, valid_to, source, embedding)
VALUES (current_setting('app.tenant_id'), %(user)s, %(attribute)s, %(value)s, %(slot)s,
        %(statement)s, %(importance)s, %(valid_from)s, %(valid_to)s, %(source)s,
        %(embedding)s)
"""

# The old version stays, marked as no longer believed; its replacement says
# when the fact stopped being true.
_CLOSE = """
WITH old AS (
    UPDATE memory_facts SET superseded_at = now() WHERE id = %(id)s RETURNING *
)
INSERT INTO memory_facts (tenant_id, user_id, attribute, value, slot, statement,
                          importance, valid_from, valid_to, source, embedding)
SELECT tenant_id, user_id, attribute, value, slot, statement, importance, valid_from,
       %(at)s, source, embedding FROM old
"""


def save_fact(
    conn: psycopg.Connection,
    user_id: str,
    fact: Fact,
    embedding: list[float],
    at: datetime,
    source: str,
) -> Outcome:
    """Record what a guest said at time `at`, resolving contradictions by slot."""
    attribute, value = fact.key
    current = conn.execute(
        "SELECT id, attribute, value, valid_from FROM memory_facts WHERE user_id = %s "
        "AND slot = %s AND superseded_at IS NULL AND valid_to IS NULL FOR UPDATE",
        (user_id, fact.slot),
    ).fetchone()

    if fact.ended:
        if current is None or current[3] > at or current[1:3] != fact.key:
            return "unchanged"
        conn.execute(_CLOSE, {"id": current[0], "at": at})
        return "ended"
    if current and current[1:3] == fact.key:
        return "unchanged"

    # An older statement arriving late is history, not news.
    late = current is not None and current[3] > at
    if current and not late:
        conn.execute(_CLOSE, {"id": current[0], "at": at})
    conn.execute(
        _INSERT,
        {
            "user": user_id,
            "attribute": attribute,
            "value": value,
            "slot": fact.slot,
            "statement": fact.statement,
            "importance": IMPORTANCE[attribute],
            "valid_from": at,
            "valid_to": current[3] if late else None,
            "source": source,
            "embedding": embedding,
        },
    )
    if late:
        return "historical"
    return "updated" if current else "new"


def facts_at(
    conn: psycopg.Connection,
    user_id: str,
    true_at: datetime,
    believed_at: datetime | None = None,
) -> list[StoredFact]:
    """What we believed at one time (default: now) about what was true at another.

    "Now" is the database's clock, which wrote `recorded_at`. The host's clock
    can be slightly behind it and miss a row saved a moment ago.
    """
    rows = conn.execute(
        "SELECT attribute, value, statement, valid_from, valid_to FROM memory_facts "
        "WHERE user_id = %(u)s AND recorded_at <= coalesce(%(b)s, now()) "
        "AND (superseded_at IS NULL OR superseded_at > coalesce(%(b)s, now())) "
        "AND valid_from <= %(t)s AND (valid_to IS NULL OR valid_to > %(t)s) "
        "ORDER BY importance DESC, valid_from",
        {"u": user_id, "t": true_at, "b": believed_at},
    ).fetchall()
    return [_fact(r) for r in rows]


# relevance × recency × importance, as a weighted sum of three 0..1 scores.
# Recency halves every 30 days. A guest has tens of rows, so this scans them
# all; the vector index would not help.
_SCORE = """
    (1 - (embedding <=> %(q)s::vector))
  + 0.5 * power(0.5, extract(epoch FROM %(now)s - {time}) / (30 * 86400))
  + 0.3 * importance / 10.0
"""


def recall_facts(
    conn: psycopg.Connection, user_id: str, query: list[float], now: datetime, k: int
) -> list[StoredFact]:
    """Allergies and diet always, then the best-scoring others, past ones included.

    Safety facts must not depend on whether the question looks like them.
    """
    rows = conn.execute(
        f"""
        SELECT attribute, value, statement, valid_from, valid_to,
               {_SCORE.format(time="coalesce(valid_to, valid_from)")} AS score,
               attribute IN ('allergy', 'diet') AND valid_to IS NULL AS always
        FROM memory_facts WHERE user_id = %(u)s AND superseded_at IS NULL
        ORDER BY always DESC, score DESC
        """,
        {"q": query, "now": now, "u": user_id},
    ).fetchall()
    always = [r for r in rows if r[6]]
    others = [r for r in rows if not r[6]]
    return [_fact(r) for r in always + others[:k]]


def recall_episodes(
    conn: psycopg.Connection, user_id: str, query: list[float], now: datetime, k: int
) -> list[tuple[datetime, str]]:
    return conn.execute(
        "SELECT happened_at, summary FROM memory_episodes WHERE user_id = %(u)s "
        f"ORDER BY {_SCORE.format(time='happened_at')} DESC LIMIT %(k)s",
        {"q": query, "now": now, "u": user_id, "k": k},
    ).fetchall()


def save_episode(
    conn: psycopg.Connection,
    user_id: str,
    thread_id: str,
    summary: str,
    importance: int,
    at: datetime,
    embedding: list[float],
) -> None:
    conn.execute(
        "INSERT INTO memory_episodes VALUES (current_setting('app.tenant_id'), "
        "%s, %s, %s, %s, %s, %s) ON CONFLICT (tenant_id, thread_id) DO UPDATE SET "
        "summary = EXCLUDED.summary, importance = EXCLUDED.importance, "
        "happened_at = EXCLUDED.happened_at, embedding = EXCLUDED.embedding",
        (user_id, thread_id, summary, importance, at, embedding),
    )


def user_hash(user_id: str) -> str:
    return hashlib.sha256(user_id.encode()).hexdigest()


def erase_user(conn: psycopg.Connection, user_id: str) -> int:
    """Right to erasure: delete every row about a guest, and block late turns."""
    deleted = 0
    for table in ("memory_facts", "memory_episodes", "conversation_turns"):
        deleted += conn.execute(
            f"DELETE FROM {table} WHERE user_id = %s", (user_id,)
        ).rowcount
    conn.execute(
        "INSERT INTO memory_erasures (tenant_id, user_hash) "
        "VALUES (current_setting('app.tenant_id'), %s) "
        "ON CONFLICT (tenant_id, user_hash) DO UPDATE SET erased_at = now()",
        (user_hash(user_id),),
    )
    return deleted


def _fact(row: tuple) -> StoredFact:
    names = ("attribute", "value", "statement", "valid_from", "valid_to", "score")
    return StoredFact(**dict(zip(names, row, strict=False)))
