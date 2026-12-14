"""Procedural memory: standing instructions a manager has given the copilot."""

from __future__ import annotations

from app.db.postgres import run_query, transaction


def save_procedure(topic: str, instruction: str) -> str:
    """Store an instruction, replacing the current one on the same topic."""
    topic = topic.strip().lower()
    with transaction() as conn:
        replaced = conn.execute(
            "UPDATE procedures SET superseded_at = now() "
            "WHERE topic = %s AND superseded_at IS NULL RETURNING instruction",
            (topic,),
        ).fetchone()
        conn.execute(
            "INSERT INTO procedures (tenant_id, topic, instruction) "
            "VALUES (current_setting('app.tenant_id'), %s, %s)",
            (topic, instruction),
        )
    was = f" It replaces: {replaced[0]}" if replaced else ""
    return f"Saved under '{topic}'. It applies from now on.{was}"


def current_procedures() -> list[tuple[str, str]]:
    return run_query(
        "SELECT topic, instruction FROM procedures WHERE superseded_at IS NULL "
        "ORDER BY topic"
    )
