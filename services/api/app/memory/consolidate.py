"""Background consolidation: finished conversations become facts and episodes.

A conversation counts as finished once no turn has arrived for IDLE. Progress
lives in Postgres (`consolidated_at`), not in Kafka offsets: the turns are
stored first, so a crash during the slow model call loses nothing and a
restart finds the conversation still pending.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from app.db.postgres import transaction
from app.memory import store
from app.memory.extraction import extract
from app.rag.embeddings import get_embedding_provider

log = logging.getLogger(__name__)

IDLE = timedelta(minutes=2)


def store_turns(turns: list[dict]) -> int:
    """Save one tenant's turns, ignoring redeliveries and erased guests."""
    stored = 0
    with transaction() as conn:
        for turn in turns:
            if not turn["user_id"]:
                continue  # an anonymous chat has nobody to remember
            stored += conn.execute(
                """
                INSERT INTO conversation_turns
                    (tenant_id, turn_id, user_id, thread_id, role, content, created_at)
                SELECT current_setting('app.tenant_id'), %(turn_id)s, %(user_id)s,
                       %(thread_id)s, %(role)s, %(content)s, %(created_at)s
                WHERE NOT EXISTS (
                    SELECT FROM memory_erasures
                    WHERE user_hash = %(hash)s AND erased_at >= %(created_at)s
                )
                ON CONFLICT DO NOTHING
                """,
                {**turn, "hash": store.user_hash(turn["user_id"])},
            ).rowcount
    return stored


def due_threads(now: datetime, idle: timedelta = IDLE) -> list[str]:
    with transaction() as conn:
        rows = conn.execute(
            "SELECT thread_id FROM conversation_turns WHERE consolidated_at IS NULL "
            "GROUP BY thread_id HAVING max(created_at) <= %s ORDER BY max(created_at)",
            (now - idle,),
        ).fetchall()
    return [r[0] for r in rows]


async def consolidate(thread_id: str) -> dict[str, int]:
    """Process one conversation's new turns. Returns fact outcomes, counted."""
    with transaction() as conn:
        turns = conn.execute(
            "SELECT turn_id, user_id, role, content, created_at FROM conversation_turns "
            "WHERE thread_id = %s AND consolidated_at IS NULL "
            "ORDER BY created_at, role DESC",  # at a tie, user before assistant
            (thread_id,),
        ).fetchall()
        if not turns:
            return {}
        user_id, at = turns[0][1], turns[-1][4]
        known = store.facts_at(conn, user_id, true_at=datetime.now(UTC))
        earlier = conn.execute(
            "SELECT summary FROM memory_episodes WHERE thread_id = %s", (thread_id,)
        ).fetchone()

    # No transaction is open during the model and embedding calls.
    result = await extract(
        [(t[2], t[3]) for t in turns],
        at,
        [f"{f.attribute} = {f.value}: {f.statement}" for f in known],
        earlier[0] if earlier else None,
    )
    vectors = get_embedding_provider().embed_documents(
        [result.summary, *(f.statement for f in result.facts)]
    )

    outcomes: dict[str, int] = {}
    with transaction() as conn:
        # Claim the turns first. If the guest was erased meanwhile they are
        # gone, and nothing learned from them may be written.
        claimed = conn.execute(
            "UPDATE conversation_turns SET consolidated_at = now() "
            "WHERE turn_id = ANY(%s) AND consolidated_at IS NULL",
            ([t[0] for t in turns],),
        ).rowcount
        if claimed != len(turns):
            return {}
        for fact, vector in zip(result.facts, vectors[1:], strict=True):
            outcome = store.save_fact(conn, user_id, fact, vector, at, "consolidator")
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
        importance = min(10, max(1, result.importance))
        store.save_episode(
            conn, user_id, thread_id, result.summary, importance, at, vectors[0]
        )
    return outcomes
