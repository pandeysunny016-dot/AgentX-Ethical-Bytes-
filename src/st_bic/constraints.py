"""Data models and internal interfaces for ST-BIC (Section 8 of PRD)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Product:
    sku: str
    category: str | None
    colour: str | None
    size: str | None
    price: float | None
    brand: str | None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BudgetConstraint:
    minimum: float | None = None
    maximum: float | None = None
    include_minimum: bool = True
    include_maximum: bool = False
    source_text: str = ""

    def matches(self, price: float | None) -> bool:
        if price is None:
            return False
        if self.minimum is not None:
            if self.include_minimum:
                if price < self.minimum:
                    return False
            else:
                if price <= self.minimum:
                    return False
        if self.maximum is not None:
            if self.include_maximum:
                if price > self.maximum:
                    return False
            else:
                if price >= self.maximum:
                    return False
        return True

    def signature(self) -> str:
        min_op = ">=" if self.include_minimum else ">"
        max_op = "<=" if self.include_maximum else "<"
        parts: list[str] = []
        if self.minimum is not None:
            parts.append(f"{min_op}{self.minimum:.2f}")
        if self.maximum is not None:
            parts.append(f"{max_op}{self.maximum:.2f}")
        return "&".join(parts) if parts else "ANY"


@dataclass
class SlotState:
    category: str | None = None
    colour: str | None = None
    size: str | None = None
    budget: BudgetConstraint | None = None
    brand: str | None = None
    negated_values: dict[str, set[str]] = field(default_factory=dict)
    confidence_by_slot: dict[str, float] = field(default_factory=dict)
    source_span_by_slot: dict[str, tuple[int, int]] = field(default_factory=dict)
    source_text_by_slot: dict[str, str] = field(default_factory=dict)
    state_version: int = 0

    def clone(self) -> SlotState:
        return SlotState(
            category=self.category,
            colour=self.colour,
            size=self.size,
            budget=self.budget,
            brand=self.brand,
            negated_values={k: set(v) for k, v in self.negated_values.items()},
            confidence_by_slot=dict(self.confidence_by_slot),
            source_span_by_slot=dict(self.source_span_by_slot),
            source_text_by_slot=dict(self.source_text_by_slot),
            state_version=self.state_version,
        )

    def get_slot(self, slot: str) -> Any:
        if slot == "category":
            return self.category
        if slot == "colour":
            return self.colour
        if slot == "size":
            return self.size
        if slot == "budget":
            return self.budget
        if slot == "brand":
            return self.brand
        raise ValueError(f"Unknown slot: {slot}")

    def set_slot(
        self,
        slot: str,
        value: Any,
        confidence: float,
        span: tuple[int, int],
        source_text: str,
    ) -> bool:
        current = self.get_slot(slot)
        changed = current != value
        if slot == "category":
            self.category = value
        elif slot == "colour":
            self.colour = value
        elif slot == "size":
            self.size = value
        elif slot == "budget":
            self.budget = value
        elif slot == "brand":
            self.brand = value
        else:
            raise ValueError(f"Unknown slot: {slot}")

        if value is None:
            self.confidence_by_slot.pop(slot, None)
            self.source_span_by_slot.pop(slot, None)
            self.source_text_by_slot.pop(slot, None)
        else:
            self.confidence_by_slot[slot] = confidence
            self.source_span_by_slot[slot] = span
            self.source_text_by_slot[slot] = source_text

        if changed:
            self.state_version += 1
        return changed

    def filled_slots(self) -> list[str]:
        slots: list[str] = []
        if self.category is not None:
            slots.append("category")
        if self.colour is not None:
            slots.append("colour")
        if self.size is not None:
            slots.append("size")
        if self.budget is not None:
            slots.append("budget")
        if self.brand is not None:
            slots.append("brand")
        return slots

    def unfilled_slots(self) -> list[str]:
        all_slots = ["category", "colour", "size", "budget", "brand"]
        filled = set(self.filled_slots())
        return [s for s in all_slots if s not in filled]

    def constraint_signature(self) -> str:
        budget_sig = self.budget.signature() if self.budget else "*"
        neg_parts = []
        for s in sorted(self.negated_values):
            vals = sorted(self.negated_values[s])
            if vals:
                neg_parts.append(f"!{s}:{','.join(vals)}")
        neg_sig = "|".join(neg_parts)
        return (
            f"cat={self.category or '*'}|"
            f"col={self.colour or '*'}|"
            f"sz={self.size or '*'}|"
            f"bgt={budget_sig}|"
            f"brd={self.brand or '*'}|"
            f"neg={neg_sig}"
        )


@dataclass(frozen=True)
class StreamEvent:
    request_id: str
    token_index: int
    raw_token: str
    is_end_of_stream: bool = False


@dataclass(frozen=True)
class SlotOperation:
    op_type: str  # SET, REPLACE, REMOVE, NEGATE
    slot: str
    old_value: Any
    new_value: Any
    confidence: float
    token_span: tuple[int, int]
    source_text: str
    state_version: int


@dataclass(frozen=True)
class RiskEstimate:
    p_winner_changes: float
    p_stays_current: float
    confidence: float
    slot_risks: dict[str, float]
    model_version: str
    reason_codes: list[str]


@dataclass(frozen=True)
class EngineDecision:
    action: str  # WAIT, PREFETCH, COMMIT, FINALIZE
    sku: str | None
    token_index: int
    candidate_count: int
    p_winner_changes: float | None
    threshold: float | None
    state_version: int
    reason_codes: tuple[str, ...]
