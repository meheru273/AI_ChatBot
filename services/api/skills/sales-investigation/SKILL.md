---
name: sales-investigation
description: Explain why sales at a branch or on a day were higher or lower than usual, with figures.
---

# Investigating a sales change

1. **Pin the comparison.** "Down" against what? Default to the same weekday in
   the previous week; if there is no earlier data, compare against the other
   days of the same week.
2. **Size it.** `sales_report` with `group_by="day"` for the branch, then for all
   branches. A dip at one branch only points to something local; a dip
   everywhere points to the day itself (weather, a holiday, an outage).
3. **Locate it in the day.** `group_by="hour"` for the bad day and the
   comparison day. A missing lunch or dinner peak is a different story from an
   even drop all day.
4. **Find the dishes.** `group_by="dish"` for both days. A drop concentrated in
   a few dishes that share an ingredient: check `check_stock` for that
   ingredient (a stock-out shows up as a dish that stopped selling).
5. **Report.** Lead with the size of the change in orders and pounds, then the
   most likely cause and the evidence for it, then what you could not rule out.
   Never state a cause the figures don't support; say "the data doesn't show
   why" instead.
