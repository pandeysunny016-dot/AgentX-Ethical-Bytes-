"""Deterministic candidate ranking and score-margin helpers (FR-07)."""
from __future__ import annotations

from dataclasses import dataclass

from st_bic.constraints import SlotState
from st_bic.search_adapter import RankedCandidate, SearchAdapter


@dataclass(frozen=True)
class RankingOutcome:
    winner: RankedCandidate | None
    top_k: list[RankedCandidate]
    score_margin: float
    state_version: int
    constraint_signature: str


class CandidateRanker:
    """Ranks candidate pools deterministically through SearchAdapter (FR-07)."""

    def __init__(self, search_adapter: SearchAdapter, top_k: int = 5) -> None:
        self.search_adapter = search_adapter
        self.top_k = top_k

    def rank(self, slot_state: SlotState, candidate_skus: set[str]) -> RankingOutcome:
        ranked = self.search_adapter.execute_search(
            slot_state=slot_state,
            candidate_skus=candidate_skus,
            top_k=self.top_k,
        )
        winner = ranked[0] if ranked else None
        if len(ranked) >= 2:
            margin = ranked[0].score - ranked[1].score
        elif len(ranked) == 1:
            margin = 1.0
        else:
            margin = 0.0

        return RankingOutcome(
            winner=winner,
            top_k=ranked,
            score_margin=round(margin, 4),
            state_version=slot_state.state_version,
            constraint_signature=slot_state.constraint_signature(),
        )
