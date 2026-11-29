"""Structured per-token telemetry and stage timing (FR-16)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any


@dataclass
class TokenTelemetryEvent:
    request_id: str
    token_index: int
    raw_token: str
    normalized_token: str
    slot_updates: list[dict[str, Any]]
    active_slots: dict[str, Any]
    state_version: int
    candidate_count: int
    top_candidates: list[str]
    current_winner_sku: str | None
    prefetch_status: str
    p_winner_changes: float | None
    slot_risks: dict[str, float]
    threshold_tau: float | None
    decision_action: str
    committed_sku: str | None
    commit_token_index: int | None
    reason_codes: list[str]
    searches_used: int
    duplicate_avoided: int
    stale_discarded: int
    stage_timings_ms: dict[str, float]
    total_latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TelemetryLogger:
    """Collects in-memory per-token telemetry traces and writes JSONL output files (FR-16)."""

    def __init__(self) -> None:
        self.events: list[TokenTelemetryEvent] = []

    def clear(self) -> None:
        self.events.clear()

    def record(self, event: TokenTelemetryEvent) -> None:
        self.events.append(event)

    def write_jsonl(self, output_path: str | Path) -> Path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for ev in self.events:
                f.write(json.dumps(ev.to_dict()) + "\n")
        return path
