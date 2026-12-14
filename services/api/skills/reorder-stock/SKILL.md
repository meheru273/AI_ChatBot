---
name: reorder-stock
description: Work out what each branch needs to order and draft the purchase orders.
---

# Reordering stock

1. `check_stock(below_par_only=true)` for the branches in question.
2. For each item below par, order enough to bring it back to **par plus one
   unit**: `quantity = par - on_hand + 1`, rounded up to a whole unit.
3. Draft one order per item with `create_purchase_order`. Leave
   `idempotency_key` empty: the default (branch, ingredient, day) stops a
   duplicate draft if you are asked twice on the same day.
4. If an order comes back "Already placed", report the existing draft; do not
   retry with a new key unless the manager explicitly asks for a second order.
5. Summarise as a list: branch, ingredient, quantity, order id. Remind the
   manager that the drafts need their approval before anything is sent.
