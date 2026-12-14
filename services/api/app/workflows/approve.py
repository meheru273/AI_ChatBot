"""Decide on proposed actions from the terminal.

uv run python -m app.workflows.approve                        # what is waiting
uv run python -m app.workflows.approve <id> yes --by sana
uv run python -m app.workflows.approve <id> no  --by sana --note "wrong batch"
uv run python -m app.workflows.approve <id> undo --by sana    # dishes back on sale
"""

from __future__ import annotations

import argparse
import asyncio

from app.db.mongo import init_mongo
from app.workflows.actions import decide, get_action, list_actions
from app.workflows.undo import undo


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.workflows.approve")
    parser.add_argument("action_id", nargs="?")
    parser.add_argument("decision", nargs="?", choices=["yes", "no", "undo"])
    parser.add_argument("--by", help="who is deciding")
    parser.add_argument("--note")
    args = parser.parse_args()

    if not args.decision:
        for action in list_actions("pending"):
            print(f"=== {action.id} ({action.kind})\n{action.summary}\n")
        return
    if not args.by:
        parser.error("--by is required: every decision has a name on it")
    if args.decision == "undo":
        print(asyncio.run(_undo(args.action_id, args.by)))
    elif decide(args.action_id, args.decision == "yes", args.by, args.note):
        print("Recorded. The recall responder acts on it within a second.")
    else:
        action = get_action(args.action_id)
        print(
            f"Already {action.status} by {action.decided_by}" if action else "Not found"
        )


async def _undo(action_id: str, by: str) -> str:
    await init_mongo()
    return await undo(action_id, by)


if __name__ == "__main__":
    main()
