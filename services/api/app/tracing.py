"""LangSmith tracing setup.

LangChain decides whether to trace by reading LANGSMITH_* from `os.environ`.
Settings loaded from a .env file never reach `os.environ`, so a key that sits
only in .env would silently produce no traces. This module bridges the two.
"""

from __future__ import annotations

import logging
import os

from app.config import Settings

logger = logging.getLogger(__name__)


def configure_tracing(settings: Settings) -> None:
    """Export LangSmith settings so every LLM, tool and graph call is traced."""
    if not settings.langsmith_tracing:
        return
    if not settings.langsmith_api_key:
        logger.warning("LANGSMITH_TRACING is on but LANGSMITH_API_KEY is unset")
        return

    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
    os.environ["LANGSMITH_TRACING_SAMPLING_RATE"] = str(settings.langsmith_sampling_rate)
    logger.info(
        "LangSmith tracing on, project %r, sampling %.0f%%",
        settings.langsmith_project,
        settings.langsmith_sampling_rate * 100,
    )
