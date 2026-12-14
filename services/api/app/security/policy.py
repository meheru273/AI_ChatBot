"""May this caller make this tool call, with these arguments?

Tool sets are already scoped by role when an agent is built (DR-29). This
checks again at the moment of the call, against the verified caller rather than
the agent's configuration, so a wiring mistake can't hand a customer a manager's
tool. It also checks arguments, which registration can't.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from app.tools import registry

# Calls that change something. They are audited before they run, not after.
WRITES = {"create_purchase_order", "remember", "save_procedure"}

MAX_ORDER_UNITS = 50
MAX_URL = 300


def may_use(role: str, tool: str) -> bool:
    """Tools outside the registry are a harness's own: plans, files, subagents.
    They touch only the agent's working state, so any role may use them, except
    `save_procedure`, which changes how the copilot behaves from then on."""
    if tool == "save_procedure":
        return role == "manager"
    entry = next((e for e in registry() if e.tool.name == tool), None)
    return entry is None or role in entry.core | entry.discoverable


def refusal(role: str, tool: str, args: dict) -> str | None:
    """Why the call is not allowed, worded for the model; None if it is."""
    if not may_use(role, tool):
        return f"Not allowed: role '{role}' may not use {tool}."
    check = _ARGUMENT_CHECKS.get(tool)
    return check(args) if check else None


def _order(args: dict) -> str | None:
    try:
        quantity = float(args.get("quantity") or 0)
    except (TypeError, ValueError):
        return None  # not a number: the tool's own schema rejects it
    if not quantity <= MAX_ORDER_UNITS:  # worded so that NaN is refused too
        return (
            f"Not allowed: orders over {MAX_ORDER_UNITS} units must be placed by a "
            "person. Report what is needed instead."
        )
    return None


def _url(args: dict) -> str | None:
    """Keep the page reader off internal addresses, and stop a long URL from
    carrying the conversation out to whoever owns the address."""
    url = str(args.get("url", ""))
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return "Not allowed: that address is malformed."
    if len(url) > MAX_URL:
        return f"Not allowed: addresses over {MAX_URL} characters."
    if parts.username or parts.password:
        return "Not allowed: addresses with a user name or password."
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return "Not allowed: internal addresses."
    try:
        if not ipaddress.ip_address(host).is_global:
            return "Not allowed: internal addresses."
    except ValueError:
        pass  # a name, not an IP address
    return None


_ARGUMENT_CHECKS = {"create_purchase_order": _order, "read_webpage": _url}
