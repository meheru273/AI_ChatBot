"""Inventory: stock per branch, and drafting purchase orders.

`create_purchase_order` is the platform's first tool that writes. Two rules
from the checklist apply to it:

- **Idempotent.** Every order carries an idempotency key, unique per tenant.
  If the model (or the harness) retries after a timeout, the second call finds
  the first order and reports it instead of placing another. With no key given,
  the key is branch + ingredient + day: one draft per item per branch per day.
- **Reversible by default.** Orders are created as `draft`. Sending one to a
  supplier is a separate, human-approved step (phase 7).
"""

from __future__ import annotations

import asyncio
from datetime import date

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from app.db.postgres import run_query

_STOCK = """
SELECT b.name, i.name, s.on_hand, s.par_level, i.unit, i.supplier, i.product_code
FROM stock_levels s
JOIN branches b ON b.id = s.branch_id
JOIN ingredients i ON i.tenant_id = s.tenant_id AND i.id = s.ingredient_id
WHERE (%(branch)s::text IS NULL OR lower(b.name) = lower(%(branch)s))
  AND (NOT %(low)s OR s.on_hand < s.par_level)
ORDER BY s.on_hand / s.par_level, b.name
"""


class CheckStockInput(BaseModel):
    branch: str | None = Field(default=None, description="Branch name; omit for all.")
    below_par_only: bool = Field(
        default=False, description="Only items below their reorder level."
    )


class CheckStockTool(BaseTool):
    name: str = "check_stock"
    description: str = (
        "Current ingredient stock per branch against its reorder (par) level, with "
        "the supplier and product code. Most urgent first. Use below_par_only=true "
        "to see what needs ordering."
    )
    args_schema: type[BaseModel] = CheckStockInput

    def _run(self, **kwargs) -> str:
        return check_stock(**kwargs)

    async def _arun(self, **kwargs) -> str:
        return await asyncio.to_thread(check_stock, **kwargs)


def check_stock(branch: str | None = None, below_par_only: bool = False) -> str:
    rows = run_query(_STOCK, {"branch": branch, "low": below_par_only})
    if not rows:
        scope = f" at {branch}" if branch else ""
        if below_par_only:
            return f"Nothing is below par{scope}."
        return f"No stock records{scope}. Check the branch name with check_stock()."
    lines = []
    for name, ingredient, on_hand, par, unit, supplier, code in rows:
        flag = "  BELOW PAR" if on_hand < par else ""
        lines.append(
            f"• {name}: {ingredient}: {on_hand:g} of {par:g} {unit}"
            f" ({supplier}, {code}){flag}"
        )
    return "\n".join(lines)


class CreatePurchaseOrderInput(BaseModel):
    branch: str = Field(description="Branch name, e.g. 'Uxbridge'.")
    ingredient: str = Field(description="Ingredient name or id, e.g. 'gochujang'.")
    quantity: float = Field(gt=0, description="How many units, in the stock unit.")
    idempotency_key: str | None = Field(
        default=None,
        description="Repeat the same key to retry safely. Omit to use "
        "branch + ingredient + today.",
    )


class CreatePurchaseOrderTool(BaseTool):
    name: str = "create_purchase_order"
    description: str = (
        "Draft a purchase order for one ingredient at one branch. Creates a DRAFT "
        "that a manager must approve; nothing is sent to the supplier. Safe to "
        "retry: a repeated call returns the existing draft instead of a duplicate."
    )
    args_schema: type[BaseModel] = CreatePurchaseOrderInput

    def _run(self, **kwargs) -> str:
        return create_purchase_order(**kwargs)

    async def _arun(self, **kwargs) -> str:
        return await asyncio.to_thread(create_purchase_order, **kwargs)


def create_purchase_order(
    branch: str, ingredient: str, quantity: float, idempotency_key: str | None = None
) -> str:
    found = run_query(
        """
        SELECT b.id, b.name, i.id, i.name, i.unit FROM branches b, ingredients i
        WHERE lower(b.name) = lower(%(b)s)
          AND (lower(i.id) = lower(%(i)s)
               OR lower(i.name) LIKE '%%' || lower(%(i)s) || '%%')
        """,
        {"b": branch, "i": ingredient},
    )
    if len(found) != 1:
        options = run_query("SELECT DISTINCT id FROM ingredients ORDER BY id")
        problem = "is ambiguous" if found else "matched nothing"
        return (
            f"'{branch}' / '{ingredient}' {problem}. Give an exact branch name and "
            f"one of these ingredient ids: {', '.join(r[0] for r in options)}."
        )
    branch_id, branch_name, ingredient_id, ingredient_name, unit = found[0]
    key = idempotency_key or f"{branch_name}:{ingredient_id}:{date.today()}"

    inserted = run_query(
        """
        INSERT INTO purchase_orders (tenant_id, idempotency_key, branch_id,
                                     ingredient_id, quantity)
        VALUES (current_setting('app.tenant_id'), %(k)s, %(b)s, %(i)s, %(q)s)
        ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
        RETURNING id
        """,
        {"k": key, "b": branch_id, "i": ingredient_id, "q": quantity},
    )
    if inserted:
        return (
            f"Draft purchase order {inserted[0][0]}: {quantity:g} {unit} of "
            f"{ingredient_name} for {branch_name}. Awaiting manager approval."
        )
    existing_id, existing_qty, status = run_query(
        "SELECT id, quantity, status FROM purchase_orders WHERE idempotency_key = %(k)s",
        {"k": key},
    )[0]
    return (
        f"Already placed under key '{key}': order {existing_id}, {existing_qty:g} "
        f"{unit} of {ingredient_name} for {branch_name} ({status}). No new order "
        "was created. Pass a different idempotency_key to order again."
    )
