"""The approval queue: actions agents propose and people decide on.

A decision is only a row update. The worker that owns the workflow sees it and
carries on, so an API request or a CLI never runs the action itself, and an
approval survives the worker being down.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from app.db.postgres import run_query

_COLUMNS = (
    "id, thread_id, kind, summary, payload, status, created_at, decided_by, "
    "decided_at, note, finished_at"
)


class Action(BaseModel):
    id: UUID
    thread_id: str
    kind: str
    summary: str
    payload: dict
    status: str
    created_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    note: str | None
    finished_at: datetime | None


def _action(row: tuple) -> Action:
    return Action(**dict(zip(Action.model_fields, row, strict=True)))


def propose(key: str, thread_id: str, kind: str, summary: str, payload: dict) -> UUID:
    """Queue an action. The same key again returns the action already queued."""
    run_query(
        "INSERT INTO agent_actions "
        "(tenant_id, idempotency_key, thread_id, kind, summary, payload) VALUES "
        "(current_setting('app.tenant_id'), %(k)s, %(t)s, %(kind)s, %(s)s, %(p)s) "
        "ON CONFLICT (tenant_id, idempotency_key) DO NOTHING",
        {"k": key, "t": thread_id, "kind": kind, "s": summary, "p": Jsonb(payload)},
    )
    return run_query(
        "SELECT id FROM agent_actions WHERE idempotency_key = %(k)s", {"k": key}
    )[0][0]


def list_actions(status: str | None = None, limit: int = 50) -> list[Action]:
    rows = run_query(
        f"SELECT {_COLUMNS} FROM agent_actions "
        "WHERE %(s)s::text IS NULL OR status = %(s)s "
        "ORDER BY created_at DESC LIMIT %(n)s",
        {"s": status, "n": limit},
    )
    return [_action(r) for r in rows]


def get_action(action_id: UUID | str) -> Action | None:
    rows = run_query(
        f"SELECT {_COLUMNS} FROM agent_actions WHERE id = %(id)s", {"id": action_id}
    )
    return _action(rows[0]) if rows else None


def decide(
    action_id: UUID | str, approved: bool, by: str, note: str | None = None
) -> bool:
    """Record a decision. False if it was already decided: the first one wins."""
    return bool(
        run_query(
            "UPDATE agent_actions SET status = %(s)s, decided_by = %(by)s, "
            "decided_at = now(), note = %(n)s "
            "WHERE id = %(id)s AND status = 'pending' RETURNING id",
            {
                "id": action_id,
                "s": "approved" if approved else "rejected",
                "by": by,
                "n": note,
            },
        )
    )


def decided_unfinished(kind: str) -> list[Action]:
    """Decisions the worker has not acted on yet."""
    rows = run_query(
        f"SELECT {_COLUMNS} FROM agent_actions WHERE kind = %(k)s "
        "AND status IN ('approved', 'rejected') AND finished_at IS NULL "
        "ORDER BY decided_at",
        {"k": kind},
    )
    return [_action(r) for r in rows]


def finish(action_id: UUID | str, status: str) -> None:
    run_query(
        "UPDATE agent_actions SET status = %(s)s, finished_at = now() WHERE id = %(id)s",
        {"id": action_id, "s": status},
    )
