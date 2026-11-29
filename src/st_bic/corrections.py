"""Scope-aware correction and late-constraint state machine (FR-13, FR-14, Section 10)."""
from __future__ import annotations

from dataclasses import dataclass

from st_bic.constraints import SlotOperation, SlotState

# Multi-token and single-token correction markers (ordered longest first)
CORRECTION_MARKERS: tuple[tuple[str, ...], ...] = (
    ("wait", "i", "meant"),
    ("sorry", "i", "meant"),
    ("no", "change", "that", "to"),
    ("change", "that", "to"),
    ("actually", "make", "it"),
    ("actually", "make", "that"),
    ("instead", "make", "that"),
    ("instead", "make", "it"),
    ("sorry", "matlab"),
    ("no", "wait"),
    ("no", "no"),
    ("scratch", "that"),
    ("make", "that"),
    ("make", "it"),
    ("change", "it", "to"),
    ("change", "to"),
    ("i", "mean"),
    ("i", "meant"),
    ("or", "rather"),
    ("actually",),
    ("instead",),
    ("oops",),
    ("sorry",),
    ("matlab",),
    ("nahi",),
    ("wait",),
    ("no",),
)

REMOVAL_MARKERS: tuple[tuple[str, str], ...] = (
    ("forget the size", "size"),
    ("remove the size", "size"),
    ("any size", "size"),
    ("no size", "size"),
    ("forget the budget", "budget"),
    ("remove the budget", "budget"),
    ("no budget", "budget"),
    ("any price", "budget"),
    ("forget the brand", "brand"),
    ("any brand", "brand"),
    ("forget the colour", "colour"),
    ("forget the color", "colour"),
    ("any colour", "colour"),
    ("any color", "colour"),
)


@dataclass
class CorrectionContext:
    state: str = "NORMAL"  # NORMAL, CORRECTION_PENDING, NEGATION_PENDING
    marker_text: str = ""
    marker_span: tuple[int, int] = (-1, -1)
    explicit_target_slot: str | None = None


def apply_typed_slot_update(
    slot_state: SlotState,
    correction_ctx: CorrectionContext,
    slot: str,
    new_value: object,
    confidence: float,
    span: tuple[int, int],
    source_text: str,
    operation_log: list[SlotOperation],
) -> SlotOperation | None:
    """Apply a slot update or scope-aware correction operation (FR-13)."""
    old_value = slot_state.get_slot(slot)

    if correction_ctx.state == "NEGATION_PENDING":
        # "not running shoes" -> negate running shoes and clear if it was active
        if isinstance(new_value, str):
            slot_state.negated_values.setdefault(slot, set()).add(new_value)
        if old_value == new_value:
            slot_state.set_slot(slot, None, 0.0, span, source_text)
        else:
            slot_state.state_version += 1
        op = SlotOperation(
            op_type="NEGATE",
            slot=slot,
            old_value=old_value,
            new_value=new_value,
            confidence=confidence,
            token_span=span,
            source_text=source_text,
            state_version=slot_state.state_version,
        )
        operation_log.append(op)
        correction_ctx.state = "NORMAL"
        correction_ctx.marker_text = ""
        correction_ctx.explicit_target_slot = None
        return op

    if correction_ctx.state == "CORRECTION_PENDING":
        # Scope-aware replacement: replace the specific slot identified by the new value!
        # Do NOT blindly pop unrelated slots.
        if isinstance(new_value, str) and slot in slot_state.negated_values:
            slot_state.negated_values[slot].discard(new_value)
        changed = slot_state.set_slot(slot, new_value, confidence, span, source_text)
        if not changed and old_value == new_value:
            # Even if same value is repeated after 'no wait white running shoes', keep correction pending
            # for the remaining tokens in the replacement phrase!
            return None
        op = SlotOperation(
            op_type="REPLACE" if old_value is not None else "SET",
            slot=slot,
            old_value=old_value,
            new_value=new_value,
            confidence=confidence,
            token_span=span,
            source_text=source_text,
            state_version=slot_state.state_version,
        )
        operation_log.append(op)
        # Keep state resilient if a multi-slot replacement phrase follows (e.g., "instead make that black sneakers from puma"),
        # clear pending flag on the first actual value change, while subsequent slots update normally.
        correction_ctx.state = "NORMAL"
        correction_ctx.marker_text = ""
        correction_ctx.explicit_target_slot = None
        return op

    # Normal state update
    if old_value is not None and old_value != new_value:
        existing_conf = slot_state.confidence_by_slot.get(slot, 0.0)
        # Never overwrite an already-populated slot during NORMAL state with a fuzzy match!
        # Explicit replacements require an exact match or a CORRECTION_PENDING marker.
        if confidence < 1.0 and existing_conf >= 0.90:
            return None
        op_type = "REPLACE"
    else:
        op_type = "SET"

    if isinstance(new_value, str) and slot in slot_state.negated_values:
        slot_state.negated_values[slot].discard(new_value)

    changed = slot_state.set_slot(slot, new_value, confidence, span, source_text)
    if not changed:
        return None

    op = SlotOperation(
        op_type=op_type,
        slot=slot,
        old_value=old_value,
        new_value=new_value,
        confidence=confidence,
        token_span=span,
        source_text=source_text,
        state_version=slot_state.state_version,
    )
    operation_log.append(op)
    return op


def apply_slot_removal(
    slot_state: SlotState,
    correction_ctx: CorrectionContext,
    slot: str,
    span: tuple[int, int],
    source_text: str,
    operation_log: list[SlotOperation],
) -> SlotOperation | None:
    """Explicitly remove a slot constraint (e.g., 'forget the size') without touching other slots."""
    old_value = slot_state.get_slot(slot)
    changed = slot_state.set_slot(slot, None, 0.0, span, source_text)
    if not changed and old_value is None:
        slot_state.state_version += 1
    op = SlotOperation(
        op_type="REMOVE",
        slot=slot,
        old_value=old_value,
        new_value=None,
        confidence=1.0,
        token_span=span,
        source_text=source_text,
        state_version=slot_state.state_version,
    )
    operation_log.append(op)
    correction_ctx.state = "NORMAL"
    correction_ctx.marker_text = ""
    correction_ctx.explicit_target_slot = None
    return op
