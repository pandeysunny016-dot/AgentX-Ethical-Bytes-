"""Speculative prefetch manager and versioned LRU cache (FR-08, FR-09, Section 9.6)."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

from st_bic.constraints import SlotState
from st_bic.ranking import CandidateRanker, RankingOutcome


@dataclass(frozen=True)
class PrefetchCacheEntry:
    constraint_signature: str
    state_version: int
    ranking_outcome: RankingOutcome
    token_index: int


@dataclass(frozen=True)
class PrefetchStepReport:
    status: str  # "SKIPPED_POOL_LARGE", "SKIPPED_BUDGET_EXHAUSTED", "CACHE_HIT", "PREFETCH_STARTED", "STALE_DISCARDED"
    entry: PrefetchCacheEntry | None
    searches_used: int
    duplicate_avoided: int
    stale_discarded: int


class SpeculativePrefetchManager:
    """Manages early local search, duplicate suppression, and version-safe caching (FR-08, FR-09)."""

    def __init__(
        self,
        ranker: CandidateRanker,
        candidate_trigger_threshold: int = 25,
        max_searches_per_request: int = 8,
        cache_capacity: int = 128,
    ) -> None:
        self.ranker = ranker
        self.candidate_trigger_threshold = candidate_trigger_threshold
        self.max_searches_per_request = max_searches_per_request
        self.cache_capacity = cache_capacity

        self._cache: OrderedDict[str, PrefetchCacheEntry] = OrderedDict()
        self.current_state_version: int = 0
        self.latest_valid_entry: PrefetchCacheEntry | None = None

        # Per-request telemetry counters
        self.searches_executed: int = 0
        self.duplicate_avoided: int = 0
        self.stale_discarded: int = 0
        self.prefetched_signatures_history: list[tuple[int, str, str | None]] = []

    def reset_for_request(self) -> None:
        self._cache.clear()
        self.current_state_version = 0
        self.latest_valid_entry = None
        self.searches_executed = 0
        self.duplicate_avoided = 0
        self.stale_discarded = 0
        self.prefetched_signatures_history.clear()
        self.ranker.search_adapter.reset_request_counters()

    def on_state_version_update(self, new_version: int, new_signature: str) -> None:
        """Update active state version and invalidate any active winner that doesn't match the new signature."""
        if new_version > self.current_state_version:
            self.current_state_version = new_version
        if self.latest_valid_entry and self.latest_valid_entry.constraint_signature != new_signature:
            self.latest_valid_entry = None

    def publish_result(
        self,
        launched_version: int,
        constraint_signature: str,
        outcome: RankingOutcome,
        token_index: int,
    ) -> PrefetchCacheEntry | None:
        """Publish a search result ONLY if its launched version & signature match current active state (FR-09)."""
        if launched_version < self.current_state_version:
            self.stale_discarded += 1
            return None

        entry = PrefetchCacheEntry(
            constraint_signature=constraint_signature,
            state_version=launched_version,
            ranking_outcome=outcome,
            token_index=token_index,
        )
        self._cache[constraint_signature] = entry
        self._cache.move_to_end(constraint_signature)
        while len(self._cache) > self.cache_capacity:
            self._cache.popitem(last=False)

        self.latest_valid_entry = entry
        winner_sku = outcome.winner.sku if outcome.winner else None
        self.prefetched_signatures_history.append((launched_version, constraint_signature, winner_sku))
        return entry

    def maybe_prefetch(
        self,
        slot_state: SlotState,
        candidate_skus: set[str],
        token_index: int,
        force: bool = False,
    ) -> PrefetchStepReport:
        """Trigger or reuse a speculative search if candidate count <= threshold or forced (e.g. end of stream)."""
        sig = slot_state.constraint_signature()
        self.on_state_version_update(slot_state.state_version, sig)

        # 1. Check versioned cache for identical constraint signature (duplicate suppression)
        if sig in self._cache:
            cached = self._cache[sig]
            self._cache.move_to_end(sig)
            # Refresh state version binding if signature is identical
            refreshed = PrefetchCacheEntry(
                constraint_signature=sig,
                state_version=slot_state.state_version,
                ranking_outcome=cached.ranking_outcome,
                token_index=cached.token_index,
            )
            self._cache[sig] = refreshed
            self.latest_valid_entry = refreshed
            self.duplicate_avoided += 1
            return PrefetchStepReport(
                status="CACHE_HIT",
                entry=refreshed,
                searches_used=self.searches_executed,
                duplicate_avoided=self.duplicate_avoided,
                stale_discarded=self.stale_discarded,
            )

        # 2. Check candidate threshold unless forced (end-of-stream verification)
        if not force:
            if not candidate_skus or len(candidate_skus) > self.candidate_trigger_threshold:
                return PrefetchStepReport(
                    status="SKIPPED_POOL_LARGE",
                    entry=None,
                    searches_used=self.searches_executed,
                    duplicate_avoided=self.duplicate_avoided,
                    stale_discarded=self.stale_discarded,
                )
            if self.searches_executed >= self.max_searches_per_request:
                return PrefetchStepReport(
                    status="SKIPPED_BUDGET_EXHAUSTED",
                    entry=None,
                    searches_used=self.searches_executed,
                    duplicate_avoided=self.duplicate_avoided,
                    stale_discarded=self.stale_discarded,
                )

        # 3. Capture state version at launch and execute search
        launched_version = slot_state.state_version
        outcome = self.ranker.rank(slot_state, candidate_skus)
        self.searches_executed += 1

        entry = self.publish_result(
            launched_version=launched_version,
            constraint_signature=sig,
            outcome=outcome,
            token_index=token_index,
        )
        if entry is None:
            return PrefetchStepReport(
                status="STALE_DISCARDED",
                entry=None,
                searches_used=self.searches_executed,
                duplicate_avoided=self.duplicate_avoided,
                stale_discarded=self.stale_discarded,
            )

        return PrefetchStepReport(
            status="PREFETCH_STARTED",
            entry=entry,
            searches_used=self.searches_executed,
            duplicate_avoided=self.duplicate_avoided,
            stale_discarded=self.stale_discarded,
        )

    def compute_wasted_searches(self, final_sku: str | None, final_signature: str) -> int:
        """Count searches executed during the stream whose results were superseded before commit/finalization."""
        if self.searches_executed == 0:
            return 0
        wasted = 0
        for _, sig, winner_sku in self.prefetched_signatures_history:
            if sig != final_signature and winner_sku != final_sku:
                wasted += 1
        return wasted
