---
name: supplier-allergen-check
description: Check whether a supplier product's allergens match what the menu declares for the dishes that use it.
---

# Checking supplier allergens against the menu

1. Find the product's spec sheet with `search_knowledge`, naming the product or
   its code (e.g. "HP-GOC-1K allergens"). Spec sheets list the 14 regulated
   allergens, "may contain" warnings, and the dishes the product goes into.
2. For each dish the sheet names, read its declared allergens with
   `find_dishes(query=<dish>)`.
3. Compare. Any allergen in the spec, or in its "may contain" line, that the
   dish does not declare is a **mismatch**. A missing declaration is a legal
   and safety problem, not a detail: list every one.
4. Report each mismatch as: dish, allergen, where the spec says it, what the
   menu says. Recommend the menu is corrected before the dish is sold again.
   Never conclude "safe" from the absence of a spec sheet: say none was found.
