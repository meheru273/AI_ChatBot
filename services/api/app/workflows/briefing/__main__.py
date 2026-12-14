"""Print the daily briefing.

uv run python -m app.workflows.briefing              # yesterday
uv run python -m app.workflows.briefing 2026-12-05
"""

from __future__ import annotations

import asyncio
import sys
from datetime import date, timedelta

from app.workflows.briefing.write import write_briefing

if __name__ == "__main__":
    chosen = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None
    print(asyncio.run(write_briefing(chosen or date.today() - timedelta(days=1))))
