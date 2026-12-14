"""What a fact is: its attribute, its value, and which facts contradict it.

Facts that can't both be true share a *slot*. A guest has one diet, so every
diet shares the slot `diet`, and "I'm vegetarian now" replaces "vegan". A guest
can have several allergies, so each gets its own slot, `allergy:sesame`.
Liking and disliking the same thing share `taste:kimchi`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.db.models import Allergen

Attribute = Literal[
    "allergy", "diet", "spice", "likes", "dislikes", "name", "household", "other"
]

# Set here rather than by the model: an allergy matters most whatever tone the
# guest mentioned it in.
IMPORTANCE: dict[str, int] = {
    "allergy": 10,
    "diet": 9,
    "dislikes": 6,
    "likes": 5,
    "spice": 5,
    "household": 5,
    "name": 5,
    "other": 4,
}
ONE_PER_GUEST = {"diet", "spice", "name"}


class Fact(BaseModel):
    """One durable fact about a guest."""

    attribute: Attribute
    value: str = Field(
        description="One to three lowercase words. For an allergy, one of: "
        + ", ".join(sorted(a.value for a in Allergen))
        + ", if one fits."
    )
    statement: str = Field(
        description="A short sentence about the guest, e.g. 'Allergic to sesame.'"
    )
    ended: bool = Field(description="True only if the guest says this is no longer true.")

    @property
    def key(self) -> tuple[str, str]:
        return self.attribute, self.value.strip().lower()

    @property
    def slot(self) -> str:
        attribute, value = self.key
        if attribute in ONE_PER_GUEST:
            return attribute
        group = "taste" if attribute in ("likes", "dislikes") else attribute
        return f"{group}:{value}"


class StoredFact(BaseModel):
    attribute: str
    value: str
    statement: str
    valid_from: datetime
    valid_to: datetime | None = None
    score: float = 0.0
