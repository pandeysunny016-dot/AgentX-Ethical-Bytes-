"""Candidate set calculation engine (FR-05, Section 9.1)."""
from __future__ import annotations

from dataclasses import dataclass, field

from st_bic.constraints import SlotState
from st_bic.indexes import CatalogueIndexes


@dataclass
class CandidatePoolResult:
    candidates: set[str]
    candidate_count: int
    state_version: int
    constraint_signature: str
    removed_by_slot: dict[str, int] = field(default_factory=dict)


class CandidateEngine:
    """Computes candidate SKU pools via smallest-first set intersections and price predicates (FR-05)."""

    def __init__(self, indexes: CatalogueIndexes) -> None:
        self.indexes = indexes

    def compute_candidates(self, slot_state: SlotState) -> CandidatePoolResult:
        active_sets: list[tuple[str, set[str]]] = []

        if slot_state.category is not None:
            active_sets.append(
                ("category", self.indexes.category_index.get(slot_state.category, set()))
            )
        if slot_state.colour is not None:
            active_sets.append(
                ("colour", self.indexes.colour_index.get(slot_state.colour, set()))
            )
        if slot_state.size is not None:
            active_sets.append(
                ("size", self.indexes.size_index.get(slot_state.size, set()))
            )
        if slot_state.brand is not None:
            active_sets.append(
                ("brand", self.indexes.brand_index.get(slot_state.brand, set()))
            )

        removed_by_slot: dict[str, int] = {}

        if not active_sets:
            current = set(self.indexes.universe)
        else:
            # Order by smallest set first for fast intersection, while recording per-slot filtering
            running = set(self.indexes.universe)
            for slot_name, slot_skus in active_sets:
                before = len(running)
                running = running & slot_skus
                removed_by_slot[slot_name] = before - len(running)
            current = running

        # Apply negated slot constraints if any ("not running shoes")
        for neg_slot, neg_vals in slot_state.negated_values.items():
            if not neg_vals or not current:
                continue
            slot_idx = self.indexes.get_slot_index(neg_slot)
            before = len(current)
            for val in neg_vals:
                current = current - slot_idx.get(val, set())
            removed_by_slot[f"not_{neg_slot}"] = before - len(current)

        # Apply numeric budget predicate over the narrowed subset
        if slot_state.budget is not None and current:
            before = len(current)
            bgt = slot_state.budget
            sku_map = self.indexes.sku_to_product
            current = {sku for sku in current if bgt.matches(sku_map[sku].price)}
            removed_by_slot["budget"] = before - len(current)

        return CandidatePoolResult(
            candidates=current,
            candidate_count=len(current),
            state_version=slot_state.state_version,
            constraint_signature=slot_state.constraint_signature(),
            removed_by_slot=removed_by_slot,
        )
