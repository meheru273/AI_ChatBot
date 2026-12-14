"""Tool registry, scoped by role.

Every tool is registered once, with the MCP server (domain) it belongs to and
the roles that may use it. A role gets two sets:

- **core** tools, bound to the model from the first call;
- **discoverable** tools, which it may load mid-task through `find_tools`.

The concierge (role `customer`) has exactly five core tools and nothing to
discover: a customer conversation is narrow, and every extra schema costs
tokens and routing accuracy. A signed-in customer (`member`) also gets
`remember`. The manager copilot starts small and discovers
the analytics and inventory tools when a task needs them (DR-29).

Roles are enforced here, at registration, so a customer agent never holds a
sales or ordering tool at all, rather than holding one and being told not to
use it. app/security/policy.py checks again when a call is made.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from langchain_core.tools import BaseTool

from app.config import get_settings
from app.tools.analytics import SalesReportTool
from app.tools.discovery import FindToolsTool
from app.tools.inventory import CheckStockTool, CreatePurchaseOrderTool
from app.tools.knowledge import SearchKnowledgeTool
from app.tools.memory import RememberTool
from app.tools.menu import FindDishesTool, RestaurantInfoTool
from app.tools.skills import ReadSkillTool
from app.tools.web import ReadWebPageTool, WebSearchTool

logger = logging.getLogger(__name__)

Role = Literal["customer", "member", "staff", "manager"]
GUESTS = ("customer", "member")  # anonymous, and signed in


@dataclass(frozen=True)
class Entry:
    tool: BaseTool
    domain: str  # the MCP server that exposes it
    core: frozenset[str]  # roles that get it bound from the start
    discoverable: frozenset[str] = frozenset()  # roles that may load it later


def _roles(*names: str) -> frozenset[str]:
    return frozenset(names)


@lru_cache
def registry() -> tuple[Entry, ...]:
    entries = [
        Entry(FindDishesTool(), "menu", _roles(*GUESTS, "staff"), _roles("manager")),
        Entry(RestaurantInfoTool(), "menu", _roles(*GUESTS, "staff"), _roles("manager")),
        Entry(SearchKnowledgeTool(), "knowledge", _roles(*GUESTS, "staff", "manager")),
        Entry(SalesReportTool(), "ordering-analytics", _roles(), _roles("manager")),
        Entry(CheckStockTool(), "inventory", _roles("staff"), _roles("manager")),
        Entry(CreatePurchaseOrderTool(), "inventory", _roles(), _roles("manager")),
        Entry(ReadSkillTool(), "skills", _roles("manager")),
        Entry(RememberTool(), "memory", _roles("member")),
    ]
    # Web access rides on the Jina key that already powers embeddings. Without
    # one the tools are left unregistered rather than registered-and-broken, so
    # the model never offers a capability that cannot work.
    settings = get_settings()
    if settings.web_search_enabled and settings.jina_api_key:
        entries += [
            Entry(WebSearchTool(), "web", _roles(*GUESTS), _roles("manager")),
            Entry(ReadWebPageTool(), "web", _roles(*GUESTS), _roles("manager")),
        ]
    elif settings.web_search_enabled:
        logger.warning("Web tools disabled: JINA_API_KEY is not set")
    return tuple(entries)


def discoverable_tools(role: Role) -> list[BaseTool]:
    return [e.tool for e in registry() if role in e.discoverable]


@lru_cache
def core_tools(role: Role) -> tuple[BaseTool, ...]:
    """Bound from the first model call. Cached so the model binding and the
    ToolNode share one set of instances."""
    tools = [e.tool for e in registry() if role in e.core]
    if discoverable_tools(role):
        tools.append(FindToolsTool(catalogue=lambda: discoverable_tools(role)))
    return tuple(tools)


def tools_for(role: Role) -> tuple[BaseTool, ...]:
    """Everything the role may ever call: what its ToolNode must be able to run."""
    return core_tools(role) + tuple(discoverable_tools(role))


def get_tools() -> tuple[BaseTool, ...]:
    """The concierge's tools: what the customer chat agent sees."""
    return core_tools("customer")


def get_tool_names() -> list[str]:
    return [tool.name for tool in get_tools()]


__all__ = [
    "Role",
    "core_tools",
    "discoverable_tools",
    "get_tool_names",
    "get_tools",
    "registry",
    "tools_for",
]
