"""Commitment gate and full-request verification (FR-11, FR-12, Section 9.7)."""
from __future__ import annotations

from st_bic.constraints import EngineDecision, Product, RiskEstimate, SlotState


class CommitmentGate:
    """Decides WAIT, PREFETCH, COMMIT, or FINALIZE based on calibrated change risk and safety checks."""

    def __init__(
        self,
        threshold_tau: float = 0.12,
        min_slot_confidence: float = 0.70,
        allow_commit_revision: bool = False,
        min_tokens_before_commit: int = 2,
    ) -> None:
        self.threshold_tau = threshold_tau
        self.min_slot_confidence = min_slot_confidence
        self.allow_commit_revision = allow_commit_revision
        self.min_tokens_before_commit = min_tokens_before_commit

        self.committed_sku: str | None = None
        self.committed_token_index: int | None = None
        self.committed_state_version: int | None = None
        self.commit_revisions: int = 0

    def reset_for_request(self) -> None:
        self.committed_sku = None
        self.committed_token_index = None
        self.committed_state_version = None
        self.commit_revisions = 0

    def verify_product_against_constraints(
        self,
        product: Product | None,
        slot_state: SlotState,
        candidate_skus: set[str],
    ) -> bool:
        """Full-constraint verification check (FR-12)."""
        if product is None:
            return False
        if product.sku not in candidate_skus:
            return False
        if slot_state.category and product.category != slot_state.category:
            return False
        if slot_state.colour and product.colour != slot_state.colour:
            return False
        if slot_state.size and product.size != slot_state.size:
            return False
        if slot_state.brand and product.brand != slot_state.brand:
            return False
        if slot_state.budget and not slot_state.budget.matches(product.price):
            return False
        for neg_slot, neg_vals in slot_state.negated_values.items():
            prod_val = getattr(product, neg_slot, None)
            if prod_val and prod_val in neg_vals:
                return False
        return True

    def decide(
        self,
        token_index: int,
        slot_state: SlotState,
        candidate_skus: set[str],
        winner: Product | None,
        risk_estimate: RiskEstimate,
        is_correction_pending: bool,
        has_pending_buffer: bool,
        prefetch_status: str,
        is_end_of_stream: bool,
    ) -> EngineDecision:
        reasons = list(risk_estimate.reason_codes)
        cand_count = len(candidate_skus)

        # If already committed and revisions are disabled:
        if self.committed_sku is not None and not self.allow_commit_revision:
            if is_end_of_stream:
                return EngineDecision(
                    action="FINALIZE",
                    sku=self.committed_sku,
                    token_index=token_index,
                    candidate_count=cand_count,
                    p_winner_changes=risk_estimate.p_winner_changes,
                    threshold=self.threshold_tau,
                    state_version=slot_state.state_version,
                    reason_codes=tuple(reasons + ["ALREADY_COMMITTED_IRREVERSIBLE"]),
                )
            return EngineDecision(
                action="WAIT",
                sku=self.committed_sku,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["ALREADY_COMMITTED_IRREVERSIBLE"]),
            )

        # End-of-stream finalization path (FR-12)
        if is_end_of_stream:
            verified = self.verify_product_against_constraints(winner, slot_state, candidate_skus)
            final_sku = winner.sku if (winner and verified) else None
            if self.committed_sku is None and final_sku is not None:
                self.committed_sku = final_sku
                self.committed_token_index = token_index
                self.committed_state_version = slot_state.state_version
            elif (
                self.allow_commit_revision
                and final_sku is not None
                and self.committed_sku != final_sku
            ):
                self.committed_sku = final_sku
                self.committed_token_index = token_index
                self.committed_state_version = slot_state.state_version
                self.commit_revisions += 1
            return EngineDecision(
                action="FINALIZE",
                sku=self.committed_sku,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["END_OF_STREAM_VERIFIED"]),
            )

        # Mid-stream safety gates (FR-11, Section 9.7)
        if winner is None or cand_count == 0:
            return EngineDecision(
                action="WAIT",
                sku=None,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["NO_VALID_WINNER"]),
            )

        if (token_index + 1) < self.min_tokens_before_commit:
            return EngineDecision(
                action="WAIT",
                sku=None,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["MIN_TOKENS_NOT_REACHED"]),
            )

        if is_correction_pending:
            return EngineDecision(
                action="WAIT",
                sku=None,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["CORRECTION_INCOMPLETE"]),
            )

        if has_pending_buffer:
            return EngineDecision(
                action="WAIT",
                sku=None,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["AMBIGUOUS_PENDING_PHRASE"]),
            )

        slot_confs = list(slot_state.confidence_by_slot.values())
        min_conf = min(slot_confs) if slot_confs else 0.0
        if min_conf < self.min_slot_confidence:
            return EngineDecision(
                action="WAIT",
                sku=None,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["LOW_SLOT_CONFIDENCE"]),
            )

        if not self.verify_product_against_constraints(winner, slot_state, candidate_skus):
            return EngineDecision(
                action="WAIT",
                sku=None,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["CONSTRAINT_VERIFICATION_FAILED"]),
            )

        # Commitment threshold check: P(winner_changes) <= tau
        if risk_estimate.p_winner_changes <= self.threshold_tau:
            if self.committed_sku is not None and self.committed_sku != winner.sku:
                self.commit_revisions += 1
            self.committed_sku = winner.sku
            self.committed_token_index = token_index
            self.committed_state_version = slot_state.state_version
            return EngineDecision(
                action="COMMIT",
                sku=winner.sku,
                token_index=token_index,
                candidate_count=cand_count,
                p_winner_changes=risk_estimate.p_winner_changes,
                threshold=self.threshold_tau,
                state_version=slot_state.state_version,
                reason_codes=tuple(reasons + ["RISK_BELOW_THRESHOLD_COMMIT"]),
            )

        action = "PREFETCH" if prefetch_status == "PREFETCH_STARTED" else "WAIT"
        return EngineDecision(
            action=action,
            sku=None,
            token_index=token_index,
            candidate_count=cand_count,
            p_winner_changes=risk_estimate.p_winner_changes,
            threshold=self.threshold_tau,
            state_version=slot_state.state_version,
            reason_codes=tuple(reasons + ["RISK_ABOVE_THRESHOLD_WAIT"]),
        )
