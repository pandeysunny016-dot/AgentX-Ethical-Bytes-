"""Request streaming lifecycle orchestrator connecting all ST-BIC components (Section 5.3)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
import tomllib
from typing import Any

from st_bic.alias_index import AliasIndex
from st_bic.candidates import CandidateEngine
from st_bic.catalogue import CatalogueLoadReport, load_catalogue
from st_bic.commitment import CommitmentGate
from st_bic.constraints import EngineDecision, StreamEvent
from st_bic.indexes import CatalogueIndexes
from st_bic.parser import StreamingSlotParser
from st_bic.prefetch import SpeculativePrefetchManager
from st_bic.ranking import CandidateRanker
from st_bic.risk import (
    BayesianIntentRiskEstimator,
    find_late_discourse_cue_index,
    is_closing_discourse_trigger,
)
from st_bic.search_adapter import SearchAdapter
from st_bic.telemetry import TelemetryLogger, TokenTelemetryEvent


@dataclass
class RequestRunOutcome:
    request_id: str
    query: str
    total_tokens: int
    selected_sku: str | None
    commit_token_index: int | None
    committed_early: bool
    words_saved: int
    earliness_fraction: float
    total_searches: int
    unique_searches: int
    duplicate_avoided: int
    stale_discarded: int
    wasted_searches: int
    final_candidate_count: int
    final_slots: dict[str, Any]
    token_latencies_ms: list[float] = field(default_factory=list)
    decisions: list[EngineDecision] = field(default_factory=list)
    traces: list[TokenTelemetryEvent] = field(default_factory=list)


class STBICStreamEngine:
    """In-process streaming product selection engine (ST-BIC)."""

    def __init__(
        self,
        catalogue_report: CatalogueLoadReport,
        indexes: CatalogueIndexes,
        alias_index: AliasIndex,
        config: dict[str, Any] | None = None,
        official_search_path: str | Path | None = None,
    ) -> None:
        self.catalogue_report = catalogue_report
        self.indexes = indexes
        self.alias_index = alias_index
        self.config = config or {}

        commit_cfg = self.config.get("commitment", {})
        prefetch_cfg = self.config.get("prefetch", {})
        budget_cfg = self.config.get("budget", {})
        risk_cfg = self.config.get("risk", {})

        self.parser = StreamingSlotParser(
            alias_index=self.alias_index,
            default_include_minimum=budget_cfg.get("default_include_minimum", True),
            default_include_maximum=budget_cfg.get("default_include_maximum", False),
            around_tolerance_ratio=budget_cfg.get("around_tolerance_ratio", 0.10),
        )
        self.candidate_engine = CandidateEngine(self.indexes)
        self.search_adapter = SearchAdapter(
            self.indexes, official_search_path=official_search_path
        )
        self.ranker = CandidateRanker(
            self.search_adapter, top_k=prefetch_cfg.get("top_k", 5)
        )
        self.prefetch_manager = SpeculativePrefetchManager(
            self.ranker,
            candidate_trigger_threshold=prefetch_cfg.get("candidate_trigger_threshold", 25),
            max_searches_per_request=prefetch_cfg.get("max_searches_per_request", 8),
            cache_capacity=prefetch_cfg.get("cache_capacity", 128),
        )
        self.risk_estimator = BayesianIntentRiskEstimator(
            self.indexes,
            beta_prior_alpha=risk_cfg.get("beta_prior_alpha", 1.0),
            beta_prior_beta=risk_cfg.get("beta_prior_beta", 3.0),
            min_category_samples=risk_cfg.get("min_category_samples", 5),
            use_calibrated_model=risk_cfg.get("use_calibrated_model", True),
        )
        self.commitment_gate = CommitmentGate(
            threshold_tau=commit_cfg.get("threshold_tau", 0.12),
            min_slot_confidence=commit_cfg.get("min_slot_confidence", 0.70),
            allow_commit_revision=commit_cfg.get("allow_commit_revision", False),
            min_tokens_before_commit=commit_cfg.get("min_tokens_before_commit", 2),
        )
        self.telemetry = TelemetryLogger()

    @classmethod
    def from_paths(
        cls,
        catalogue_path: str | Path,
        aliases_path: str | Path | None = None,
        config_path: str | Path | None = None,
        official_search_path: str | Path | None = None,
    ) -> STBICStreamEngine:
        cfg: dict[str, Any] = {}
        if config_path is not None and Path(config_path).exists():
            with Path(config_path).open("rb") as f:
                cfg = tomllib.load(f)

        report = load_catalogue(catalogue_path)
        indexes = CatalogueIndexes.build(report.products)
        trigram_cfg = cfg.get("trigram", {})
        alias_index = AliasIndex(
            min_similarity=trigram_cfg.get("min_similarity", 0.52),
            min_margin=trigram_cfg.get("min_margin", 0.12),
            similarity_metric=trigram_cfg.get("similarity_metric", "dice"),
        )
        alias_index.build_from_catalogue_and_config(report.products, aliases_path=aliases_path)
        return cls(
            catalogue_report=report,
            indexes=indexes,
            alias_index=alias_index,
            config=cfg,
            official_search_path=official_search_path,
        )

    def start_request(self) -> None:
        """Reset all per-request state so no slot or cache state leaks across requests (Section 5.3)."""
        self.parser.reset()
        self.prefetch_manager.reset_for_request()
        self.commitment_gate.reset_for_request()

    def process_event(
        self,
        event: StreamEvent,
        baseline_wait_until_end: bool = False,
    ) -> tuple[EngineDecision, TokenTelemetryEvent]:
        """Process a single incoming token event and return the decision and telemetry trace."""
        t0 = time.perf_counter()

        # Stage 1: Parse token & update slot/correction state
        tp0 = time.perf_counter()
        parse_res = self.parser.ingest_token(
            token_index=event.token_index,
            raw_token=event.raw_token,
            is_end_of_stream=event.is_end_of_stream,
        )
        self.search_adapter.current_query_text = " ".join(self.parser.raw_tokens)
        slot_state = self.parser.slot_state
        t_parse_ms = (time.perf_counter() - tp0) * 1000.0

        # Stage 2: Compute candidate pool
        tc0 = time.perf_counter()
        pool = self.candidate_engine.compute_candidates(slot_state)
        t_cand_ms = (time.perf_counter() - tc0) * 1000.0

        # Stage 3: Speculative prefetch (or wait-until-end search if baseline_wait_until_end=True)
        ts0 = time.perf_counter()
        if baseline_wait_until_end:
            if event.is_end_of_stream:
                prefetch_rep = self.prefetch_manager.maybe_prefetch(
                    slot_state, pool.candidates, event.token_index, force=True
                )
            else:
                self.prefetch_manager.on_state_version_update(
                    slot_state.state_version, pool.constraint_signature
                )
                from st_bic.prefetch import PrefetchStepReport

                prefetch_rep = PrefetchStepReport(
                    status="BASELINE_WAITING_FOR_EOS",
                    entry=None,
                    searches_used=self.prefetch_manager.searches_executed,
                    duplicate_avoided=self.prefetch_manager.duplicate_avoided,
                    stale_discarded=self.prefetch_manager.stale_discarded,
                )
        else:
            prefetch_rep = self.prefetch_manager.maybe_prefetch(
                slot_state,
                pool.candidates,
                event.token_index,
                force=event.is_end_of_stream,
            )
        t_search_ms = (time.perf_counter() - ts0) * 1000.0

        active_entry = self.prefetch_manager.latest_valid_entry
        winner_prod = (
            active_entry.ranking_outcome.winner.product
            if (active_entry and active_entry.ranking_outcome.winner)
            else None
        )
        top_cands = (
            [c.sku for c in active_entry.ranking_outcome.top_k]
            if active_entry
            else sorted(pool.candidates)[:5]
        )

        # Stage 4: Bayesian risk estimation & commitment gate
        tr0 = time.perf_counter()
        raw_toks = list(self.parser.raw_tokens)
        has_resolved_corr = any(
            op.op_type in ("REPLACE", "REMOVE", "NEGATE")
            or (
                op.op_type == "SET"
                and op.token_span[0] > self.parser.correction_ctx.marker_span[0] >= 0
            )
            for op in self.parser.operation_log
        )
        late_idx = find_late_discourse_cue_index(raw_toks)
        has_slot_after_late = (
            late_idx is not None
            and any(op.token_span[0] > late_idx for op in self.parser.operation_log)
        )
        effective_pending_buf = (
            False
            if is_closing_discourse_trigger(raw_toks)
            else parse_res.has_pending_buffer
        )

        risk_est = self.risk_estimator.estimate_risk(
            request_id=event.request_id,
            token_index=event.token_index,
            slot_state=slot_state,
            candidate_skus=pool.candidates,
            winner=winner_prod,
            parser_confidence=parse_res.parser_confidence,
            is_correction_pending=parse_res.is_correction_pending,
            has_pending_buffer=effective_pending_buf,
            raw_tokens=raw_toks,
            has_resolved_correction=has_resolved_corr,
            has_slot_after_late_cue=has_slot_after_late,
        )

        if baseline_wait_until_end:
            if event.is_end_of_stream:
                final_sku = winner_prod.sku if winner_prod else None
                self.commitment_gate.committed_sku = final_sku
                self.commitment_gate.committed_token_index = event.token_index
                decision = EngineDecision(
                    action="FINALIZE",
                    sku=final_sku,
                    token_index=event.token_index,
                    candidate_count=pool.candidate_count,
                    p_winner_changes=risk_est.p_winner_changes,
                    threshold=0.0,
                    state_version=slot_state.state_version,
                    reason_codes=("BASELINE_WAIT_UNTIL_END",),
                )
            else:
                decision = EngineDecision(
                    action="WAIT",
                    sku=None,
                    token_index=event.token_index,
                    candidate_count=pool.candidate_count,
                    p_winner_changes=risk_est.p_winner_changes,
                    threshold=0.0,
                    state_version=slot_state.state_version,
                    reason_codes=("BASELINE_WAIT_UNTIL_END",),
                )
        else:
            decision = self.commitment_gate.decide(
                token_index=event.token_index,
                slot_state=slot_state,
                candidate_skus=pool.candidates,
                winner=winner_prod,
                risk_estimate=risk_est,
                is_correction_pending=parse_res.is_correction_pending,
                has_pending_buffer=effective_pending_buf,
                prefetch_status=prefetch_rep.status,
                is_end_of_stream=event.is_end_of_stream,
            )
        t_risk_ms = (time.perf_counter() - tr0) * 1000.0
        total_ms = (time.perf_counter() - t0) * 1000.0

        active_slots_dict = {
            "category": slot_state.category,
            "colour": slot_state.colour,
            "size": slot_state.size,
            "budget": slot_state.budget.signature() if slot_state.budget else None,
            "brand": slot_state.brand,
        }
        slot_updates_list = [
            {
                "op_type": op.op_type,
                "slot": op.slot,
                "old_value": (
                    op.old_value.signature()
                    if hasattr(op.old_value, "signature")
                    else op.old_value
                ),
                "new_value": (
                    op.new_value.signature()
                    if hasattr(op.new_value, "signature")
                    else op.new_value
                ),
                "source_text": op.source_text,
            }
            for op in parse_res.operations
        ]

        trace = TokenTelemetryEvent(
            request_id=event.request_id,
            token_index=event.token_index,
            raw_token=event.raw_token,
            normalized_token=parse_res.normalized_token,
            slot_updates=slot_updates_list,
            active_slots=active_slots_dict,
            state_version=slot_state.state_version,
            candidate_count=pool.candidate_count,
            top_candidates=top_cands,
            current_winner_sku=winner_prod.sku if winner_prod else None,
            prefetch_status=prefetch_rep.status,
            p_winner_changes=risk_est.p_winner_changes,
            slot_risks=risk_est.slot_risks,
            threshold_tau=decision.threshold,
            decision_action=decision.action,
            committed_sku=self.commitment_gate.committed_sku,
            commit_token_index=self.commitment_gate.committed_token_index,
            reason_codes=list(decision.reason_codes),
            searches_used=prefetch_rep.searches_used,
            duplicate_avoided=prefetch_rep.duplicate_avoided,
            stale_discarded=prefetch_rep.stale_discarded,
            stage_timings_ms={
                "parse_ms": round(t_parse_ms, 4),
                "candidates_ms": round(t_cand_ms, 4),
                "search_ms": round(t_search_ms, 4),
                "risk_gate_ms": round(t_risk_ms, 4),
            },
            total_latency_ms=round(total_ms, 4),
        )
        self.telemetry.record(trace)
        return decision, trace

    def run_request(
        self,
        request_id: str,
        query: str | list[str],
        baseline_wait_until_end: bool = False,
    ) -> RequestRunOutcome:
        """Stream an entire request word-by-word and return comprehensive metrics."""
        self.start_request()
        words = query.split() if isinstance(query, str) else list(query)
        query_text = " ".join(words)
        n = len(words)

        decisions: list[EngineDecision] = []
        traces: list[TokenTelemetryEvent] = []
        latencies: list[float] = []

        for idx, word in enumerate(words):
            ev = StreamEvent(
                request_id=request_id,
                token_index=idx,
                raw_token=word,
                is_end_of_stream=(idx == n - 1),
            )
            dec, tr = self.process_event(ev, baseline_wait_until_end=baseline_wait_until_end)
            decisions.append(dec)
            traces.append(tr)
            latencies.append(tr.total_latency_ms)

        selected_sku = self.commitment_gate.committed_sku
        commit_idx = self.commitment_gate.committed_token_index
        committed_early = commit_idx is not None and commit_idx < (n - 1)
        words_saved = max(0, (n - 1) - commit_idx) if commit_idx is not None else 0
        earliness_frac = (words_saved / n) if n > 0 else 0.0

        final_sig = self.parser.slot_state.constraint_signature()
        wasted = self.prefetch_manager.compute_wasted_searches(selected_sku, final_sig)
        final_pool = self.candidate_engine.compute_candidates(self.parser.slot_state)

        return RequestRunOutcome(
            request_id=request_id,
            query=query_text,
            total_tokens=n,
            selected_sku=selected_sku,
            commit_token_index=commit_idx,
            committed_early=committed_early,
            words_saved=words_saved,
            earliness_fraction=round(earliness_frac, 4),
            total_searches=self.prefetch_manager.searches_executed,
            unique_searches=len(self.search_adapter.unique_signatures_searched),
            duplicate_avoided=self.prefetch_manager.duplicate_avoided,
            stale_discarded=self.prefetch_manager.stale_discarded,
            wasted_searches=wasted,
            final_candidate_count=final_pool.candidate_count,
            final_slots={
                "category": self.parser.slot_state.category,
                "colour": self.parser.slot_state.colour,
                "size": self.parser.slot_state.size,
                "budget": (
                    self.parser.slot_state.budget.signature()
                    if self.parser.slot_state.budget
                    else None
                ),
                "brand": self.parser.slot_state.brand,
            },
            token_latencies_ms=latencies,
            decisions=decisions,
            traces=traces,
        )
