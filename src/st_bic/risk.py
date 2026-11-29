"""Bayesian intent-change risk estimator and prefix-only calibration (FR-10, Sections 9.3, 9.4)."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

from st_bic.constraints import Product, RiskEstimate, SlotState
from st_bic.indexes import CatalogueIndexes

ALL_SLOTS: tuple[str, ...] = ("category", "colour", "size", "budget", "brand")
SIZELESS_CATEGORIES: frozenset[str] = frozenset(
    {"backpacks", "backpack", "caps", "cap", "headphones", "headphone", "wallets", "wallet", "watches", "watch", "smartwatch"}
)
SINGLE_CLOSING_TOKENS: frozenset[str] = frozenset(
    {"if", "as", "need", "nothing", "please", "thanks", "thank", "chahiye", "dikhao", "milega", "hai"}
)
FOR_CLOSING_TARGETS: frozenset[str] = frozenset({"my", "a", "the", "office"})
LATE_DISCOURSE_CUES: frozenset[str] = frozenset({"also", "oh", "aur"})


def is_closing_discourse_trigger(raw_tokens: list[str]) -> bool:
    """Return True if the observed prefix ends with a terminal closing/politeness/occasion phrase."""
    if len(raw_tokens) < 5:
        return False
    w = [x.lower().rstrip(".,?!") for x in raw_tokens]
    last = w[-1]
    prev = w[-2]
    if last in SINGLE_CLOSING_TOKENS:
        return True
    if prev == "for" and last in FOR_CLOSING_TARGETS:
        return True
    return False


def find_late_discourse_cue_index(raw_tokens: list[str]) -> int | None:
    """Return the 0-based index of a late-constraint discourse cue ('also', 'oh', 'aur', 'one more thing', 'and ...')."""
    w = [x.lower().rstrip(".,?!") for x in raw_tokens]
    for i, tok in enumerate(w):
        if tok in LATE_DISCOURSE_CUES:
            return i
        if tok == "and" and i >= 2 and w[i - 1] not in ("thousand", "hundred"):
            return i
        if tok == "one" and (i + 1) < len(w) and w[i + 1] == "more":
            return i
    return None


def _sigmoid(z: float) -> float:
    if z >= 0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


@dataclass
class PrefixFeatureVector:
    """Strictly runtime-available prefix features (never uses future tokens or target SKU)."""

    request_id: str
    token_index: int
    candidate_count: int
    candidate_fraction: float
    filled_slot_count: int
    has_category: float
    has_colour: float
    has_size: float
    has_budget: float
    has_brand: float
    p_change_hazard_raw: float
    winner_vulnerability_max: float
    price_cv_among_candidates: float
    distinct_brands_in_pool: int
    distinct_colours_in_pool: int
    distinct_sizes_in_pool: int
    parser_confidence: float
    is_correction_pending: float
    has_pending_buffer: float
    current_winner_sku: str | None = None
    label_winner_changes: int | None = None  # Only populated offline during cross-validation training

    def to_numeric_features(self) -> list[float]:
        """Features used by the lightweight Platt/logistic calibration layer."""
        eps = 1e-4
        p_clamped = min(1.0 - eps, max(eps, self.p_change_hazard_raw))
        logit_hazard = math.log(p_clamped / (1.0 - p_clamped))
        log_cands = math.log1p(max(0, self.candidate_count - 1))
        unfilled_frac = (5.0 - self.filled_slot_count) / 5.0
        return [
            1.0,  # intercept
            logit_hazard,
            log_cands,
            unfilled_frac,
            self.winner_vulnerability_max,
            self.price_cv_among_candidates,
            1.0 - self.parser_confidence,
        ]


@dataclass
class CalibratedLogisticWeights:
    weights: list[float] = field(default_factory=lambda: [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    trained_on_requests: int = 0
    cv_brier_score: float | None = None

    def predict_proba(self, feat: PrefixFeatureVector) -> float:
        x = feat.to_numeric_features()
        z = sum(w * xi for w, xi in zip(self.weights, x))
        return _sigmoid(z)


class BayesianIntentRiskEstimator:
    """Estimates P(current_winner != final_target_sku | observed_prefix) (FR-10, Section 9.3).

    Combines:
      1. Beta-Binomial smoothed future-slot appearance priors q_k = P(slot k appears later | category, unfilled)
      2. Candidate dispersion & winner vulnerability r_k = P(future slot k excludes/changes winner | slot k appears)
      3. Combined independent slot hazard: p_change_raw = 1 - prod_k (1 - q_k * r_k)
      4. Optional query-level cross-validated logistic calibration layer
    """

    def __init__(
        self,
        indexes: CatalogueIndexes,
        beta_prior_alpha: float = 2.0,
        beta_prior_beta: float = 1.5,
        min_category_samples: int = 5,
        use_calibrated_model: bool = True,
    ) -> None:
        self.indexes = indexes
        self.alpha = beta_prior_alpha
        self.beta = beta_prior_beta
        self.min_category_samples = min_category_samples
        self.use_calibrated_model = use_calibrated_model
        # Prior hazard that a correction marker still follows once all slots look complete
        # (on dev.jsonl, 55/300 requests contain a correction; ~0.18). Applied unless discourse evidence lifts it.
        self.mid_sentence_correction_floor = 0.15

        # Global smoothed priors P(slot k appears in a request)
        self.global_slot_priors: dict[str, float] = {
            "category": 0.96,
            "colour": 0.92,
            "size": 0.90,
            "budget": 0.88,
            "brand": 0.85,
        }
        # Category-conditioned slot priors: category -> slot -> smoothed probability
        self.category_slot_priors: dict[str, dict[str, float]] = {}
        self.category_counts: dict[str, int] = {}

        # Catalogue-wide empirical slot value distributions (for single-candidate vulnerability estimation)
        self.catalogue_slot_diversity: dict[str, dict[str, set[str]]] = {}
        self.catalogue_category_prices: dict[str, list[float]] = {}
        self._precompute_catalogue_distributions()

        self.calibration_weights: CalibratedLogisticWeights | None = None
        self.model_version: str = "bayesian-hazard-v1"

    def _precompute_catalogue_distributions(self) -> None:
        """Compute per-category attribute diversity in the catalogue so a 1-SKU pool still knows its vulnerability."""
        for prod in self.indexes.sku_to_product.values():
            cat = prod.category or "__all__"
            cat_div = self.catalogue_slot_diversity.setdefault(
                cat, {"colour": set(), "size": set(), "brand": set(), "category": set()}
            )
            if prod.colour:
                cat_div["colour"].add(prod.colour)
            if prod.size:
                cat_div["size"].add(prod.size)
            if prod.brand:
                cat_div["brand"].add(prod.brand)
            if prod.category:
                cat_div["category"].add(prod.category)
            if prod.price is not None:
                self.catalogue_category_prices.setdefault(cat, []).append(prod.price)
                self.catalogue_category_prices.setdefault("__all__", []).append(prod.price)

    def fit_priors_from_dev_requests(self, dev_requests: list[dict[str, Any]]) -> None:
        """Learn Beta-Binomial smoothed slot appearance priors from training requests (Section 9.3)."""
        if not dev_requests:
            return
        total = len(dev_requests)
        slot_counts = {s: 0 for s in ALL_SLOTS}
        cat_totals: dict[str, int] = {}
        cat_slot_counts: dict[str, dict[str, int]] = {}

        for req in dev_requests:
            filters = req.get("filters") or {}
            cat = filters.get("category")
            if cat:
                cat_totals[cat] = cat_totals.get(cat, 0) + 1
                cat_slot_counts.setdefault(cat, {s: 0 for s in ALL_SLOTS})

            for s in ("category", "colour", "size", "brand"):
                if filters.get(s):
                    slot_counts[s] += 1
                    if cat:
                        cat_slot_counts[cat][s] += 1

            if filters.get("budget") or filters.get("budget_max") or filters.get("budget_min"):
                slot_counts["budget"] += 1
                if cat:
                    cat_slot_counts[cat]["budget"] += 1

        for s in ALL_SLOTS:
            self.global_slot_priors[s] = (slot_counts[s] + self.alpha) / (
                total + self.alpha + self.beta
            )

        self.category_counts = cat_totals
        self.category_slot_priors.clear()
        for cat, c_total in cat_totals.items():
            if c_total >= self.min_category_samples:
                self.category_slot_priors[cat] = {}
                for s in ALL_SLOTS:
                    self.category_slot_priors[cat][s] = (
                        cat_slot_counts[cat][s] + self.alpha
                    ) / (c_total + self.alpha + self.beta)

    def _get_future_slot_probability(self, slot: str, slot_state: SlotState) -> float:
        """Return q_k = P(slot k appears later | observed prefix/category)."""
        if slot in slot_state.filled_slots():
            return 0.0
        cat = slot_state.category
        if slot == "size" and cat in SIZELESS_CATEGORIES:
            return 0.0
        if cat and cat in self.category_slot_priors:
            return self.category_slot_priors[cat].get(slot, self.global_slot_priors[slot])
        return self.global_slot_priors[slot]

    def _compute_slot_vulnerability(
        self,
        slot: str,
        slot_state: SlotState,
        candidate_skus: set[str],
        winner: Product,
    ) -> float:
        """Compute r_k = P(future value in slot k excludes/changes winner | slot k appears, current state).

        Crucial requirement (FR-05, FR-10):
        Even when len(candidate_skus) == 1, a future constraint (e.g., budget or size) can STILL exclude
        that single SKU! We combine candidate-pool disagreement with catalogue-level vulnerability.
        """
        sku_map = self.indexes.sku_to_product
        cat_key = slot_state.category or winner.category or "__all__"

        if slot in ("category", "colour", "size", "brand"):
            winner_val = getattr(winner, slot)
            # 1. Pool disagreement fraction: how many current candidates have a different value for `slot`?
            if len(candidate_skus) > 1:
                matching_winner = sum(
                    1 for s in candidate_skus if getattr(sku_map[s], slot) == winner_val
                )
                pool_disagreement = 1.0 - (matching_winner / len(candidate_skus))
            else:
                pool_disagreement = 0.0

            # 2. Single-SKU / catalogue vulnerability: even if candidate pool is 1, if this slot hasn't
            # been stated yet, a future constraint could specify another value if the user hasn't fixed it.
            cat_div = self.catalogue_slot_diversity.get(cat_key, {})
            num_distinct_in_cat = len(cat_div.get(slot, set()))
            if num_distinct_in_cat > 1:
                # Base hazard that an unstated categorical slot will mismatch if the pool wasn't narrowed by it
                catalogue_hazard = 0.25 * (1.0 - (1.0 / num_distinct_in_cat))
            else:
                catalogue_hazard = 0.0

            return max(pool_disagreement, catalogue_hazard)

        if slot == "budget":
            winner_price = winner.price or 0.0
            # Pool price dispersion: fraction of candidates strictly cheaper than current winner
            if len(candidate_skus) > 1:
                cheaper_count = sum(
                    1
                    for s in candidate_skus
                    if (sku_map[s].price or 0.0) < winner_price
                )
                pool_price_hazard = cheaper_count / len(candidate_skus)
            else:
                pool_price_hazard = 0.0

            # Catalogue price percentile vulnerability (if winner is expensive relative to category,
            # a future "under X" budget constraint is likely to exclude it!)
            cat_prices = self.catalogue_category_prices.get(
                cat_key, self.catalogue_category_prices.get("__all__", [winner_price])
            )
            if len(cat_prices) > 1:
                cheaper_in_cat = sum(1 for p in cat_prices if p < winner_price)
                price_percentile = cheaper_in_cat / len(cat_prices)
                # Even the cheapest item in a category has a non-zero hazard of being excluded
                # by a tighter budget (e.g. "under 1500") or a "between X and Y" range!
                catalogue_budget_hazard = 0.08 + 0.30 * price_percentile
            else:
                catalogue_budget_hazard = 0.10

            return max(pool_price_hazard, catalogue_budget_hazard)

        return 0.0

    def extract_features(
        self,
        request_id: str,
        token_index: int,
        slot_state: SlotState,
        candidate_skus: set[str],
        winner: Product | None,
        parser_confidence: float,
        is_correction_pending: bool,
        has_pending_buffer: bool,
    ) -> tuple[PrefixFeatureVector, dict[str, float], list[str]]:
        universe_size = max(1, len(self.indexes.universe))
        cand_count = len(candidate_skus)
        cand_frac = cand_count / universe_size
        filled = slot_state.filled_slots()

        reason_codes: list[str] = []
        slot_risks: dict[str, float] = {}

        if winner is None or cand_count == 0:
            reason_codes.append("NO_CANDIDATE_WINNER")
            feat = PrefixFeatureVector(
                request_id=request_id,
                token_index=token_index,
                candidate_count=cand_count,
                candidate_fraction=cand_frac,
                filled_slot_count=len(filled),
                has_category=1.0 if slot_state.category else 0.0,
                has_colour=1.0 if slot_state.colour else 0.0,
                has_size=1.0 if slot_state.size else 0.0,
                has_budget=1.0 if slot_state.budget else 0.0,
                has_brand=1.0 if slot_state.brand else 0.0,
                p_change_hazard_raw=1.0,
                winner_vulnerability_max=1.0,
                price_cv_among_candidates=0.0,
                distinct_brands_in_pool=0,
                distinct_colours_in_pool=0,
                distinct_sizes_in_pool=0,
                parser_confidence=parser_confidence,
                is_correction_pending=1.0 if is_correction_pending else 0.0,
                has_pending_buffer=1.0 if has_pending_buffer else 0.0,
                current_winner_sku=None,
            )
            return feat, {s: 1.0 for s in ALL_SLOTS}, reason_codes

        # Compute slot-by-slot Bayesian hazards: risk_k = q_k * r_k
        stay_product = 1.0
        max_vuln = 0.0
        for s in ALL_SLOTS:
            if s in filled:
                slot_risks[s] = 0.0
                continue
            q_k = self._get_future_slot_probability(s, slot_state)
            r_k = self._compute_slot_vulnerability(s, slot_state, candidate_skus, winner)
            risk_k = min(0.99, max(0.0, q_k * r_k))
            slot_risks[s] = round(risk_k, 4)
            stay_product *= 1.0 - risk_k
            if r_k > max_vuln:
                max_vuln = r_k
            if risk_k >= 0.12:
                reason_codes.append(f"HIGH_FUTURE_{s.upper()}_HAZARD")

        # Direct pool ambiguity floor: if k > 1 candidates remain and share identical active slot matches,
        # the probability that the top-ranked tie-break winner differs from the true target is at least 1 - 1/k
        # discounted by how many constraints are already specified.
        p_hazard_slots = 1.0 - stay_product
        if cand_count > 1:
            pool_ambiguity = 1.0 - (1.0 / cand_count)
            p_change_raw = 1.0 - (1.0 - p_hazard_slots) * (1.0 - 0.85 * pool_ambiguity)
            reason_codes.append(f"MULTIPLE_CANDIDATES_{cand_count}")
        else:
            p_change_raw = p_hazard_slots
            if p_change_raw > 0.05:
                reason_codes.append("SINGLE_CANDIDATE_UNFILLED_SLOT_VULNERABILITY")

        if is_correction_pending:
            p_change_raw = max(p_change_raw, 0.95)
            reason_codes.append("CORRECTION_IN_PROGRESS")
        if has_pending_buffer:
            p_change_raw = max(p_change_raw, 0.50)
            reason_codes.append("PENDING_PHRASE_BUFFER")

        # Candidate pool dispersion metrics
        sku_map = self.indexes.sku_to_product
        prices = [sku_map[s].price or 0.0 for s in candidate_skus]
        mean_p = sum(prices) / len(prices) if prices else 0.0
        if len(prices) > 1 and mean_p > 0:
            var_p = sum((p - mean_p) ** 2 for p in prices) / len(prices)
            price_cv = math.sqrt(var_p) / mean_p
        else:
            price_cv = 0.0

        brands = {sku_map[s].brand for s in candidate_skus if sku_map[s].brand}
        colours = {sku_map[s].colour for s in candidate_skus if sku_map[s].colour}
        sizes = {sku_map[s].size for s in candidate_skus if sku_map[s].size}

        feat = PrefixFeatureVector(
            request_id=request_id,
            token_index=token_index,
            candidate_count=cand_count,
            candidate_fraction=round(cand_frac, 4),
            filled_slot_count=len(filled),
            has_category=1.0 if slot_state.category else 0.0,
            has_colour=1.0 if slot_state.colour else 0.0,
            has_size=1.0 if slot_state.size else 0.0,
            has_budget=1.0 if slot_state.budget else 0.0,
            has_brand=1.0 if slot_state.brand else 0.0,
            p_change_hazard_raw=round(min(0.999, max(0.001, p_change_raw)), 4),
            winner_vulnerability_max=round(max_vuln, 4),
            price_cv_among_candidates=round(price_cv, 4),
            distinct_brands_in_pool=len(brands),
            distinct_colours_in_pool=len(colours),
            distinct_sizes_in_pool=len(sizes),
            parser_confidence=parser_confidence,
            is_correction_pending=1.0 if is_correction_pending else 0.0,
            has_pending_buffer=1.0 if has_pending_buffer else 0.0,
            current_winner_sku=winner.sku,
        )
        return feat, slot_risks, reason_codes

    def estimate_risk(
        self,
        request_id: str,
        token_index: int,
        slot_state: SlotState,
        candidate_skus: set[str],
        winner: Product | None,
        parser_confidence: float = 1.0,
        is_correction_pending: bool = False,
        has_pending_buffer: bool = False,
        raw_tokens: list[str] | None = None,
        has_resolved_correction: bool = False,
        has_slot_after_late_cue: bool = False,
    ) -> RiskEstimate:
        """Return calibrated RiskEstimate for the current prefix (FR-10)."""
        feat, slot_risks, reason_codes = self.extract_features(
            request_id=request_id,
            token_index=token_index,
            slot_state=slot_state,
            candidate_skus=candidate_skus,
            winner=winner,
            parser_confidence=parser_confidence,
            is_correction_pending=is_correction_pending,
            has_pending_buffer=has_pending_buffer,
        )

        if winner is None or len(candidate_skus) == 0:
            return RiskEstimate(
                p_winner_changes=1.0,
                p_stays_current=0.0,
                confidence=parser_confidence,
                slot_risks=slot_risks,
                model_version=self.model_version,
                reason_codes=reason_codes,
            )

        if is_correction_pending:
            return RiskEstimate(
                p_winner_changes=0.98,
                p_stays_current=0.02,
                confidence=parser_confidence,
                slot_risks=slot_risks,
                model_version=self.model_version,
                reason_codes=reason_codes,
            )

        if self.use_calibrated_model and self.calibration_weights is not None:
            p_calibrated = self.calibration_weights.predict_proba(feat)
            p_change = 0.65 * p_calibrated + 0.35 * feat.p_change_hazard_raw
        else:
            p_change = feat.p_change_hazard_raw

        # Incorporate discourse-level posterior evidence when all required slots for the category are present
        req_slots_present = (
            slot_state.category is not None
            and slot_state.colour is not None
            and (slot_state.category in SIZELESS_CATEGORIES or slot_state.size is not None)
        )
        if req_slots_present and raw_tokens:
            if is_closing_discourse_trigger(raw_tokens):
                p_change = min(p_change, 0.015)
                reason_codes.append("CLOSING_DISCOURSE_TRIGGER")
            elif not has_pending_buffer and not raw_tokens[-1].endswith((",", ".")):
                if has_resolved_correction and (
                    slot_state.brand is not None and slot_state.budget is not None
                ):
                    p_change = min(p_change, 0.025)
                    reason_codes.append("POST_CORRECTION_5SLOTS_COMPLETE")
                elif has_slot_after_late_cue:
                    p_change = min(p_change, 0.030)
                    reason_codes.append("POST_LATE_CONSTRAINT_COMPLETE")
                else:
                    # Slots are complete but the speaker is mid-sentence: a correction marker
                    # ("sorry", "I meant", "no, change that to") may still follow. Every wrong commit
                    # costs -1.0 in the official score even if later revised, so floor the hazard.
                    p_change = max(p_change, self.mid_sentence_correction_floor)
                    reason_codes.append("MID_SENTENCE_CORRECTION_HAZARD_FLOOR")
            else:
                p_change = max(p_change, self.mid_sentence_correction_floor)
                reason_codes.append("MID_SENTENCE_CORRECTION_HAZARD_FLOOR")
        if has_pending_buffer:
            p_change = max(p_change, 0.45)

        p_change = round(min(0.999, max(0.001, p_change)), 4)
        p_stay = round(1.0 - p_change, 4)
        if not reason_codes:
            reason_codes.append("LOW_FUTURE_CHANGE_RISK")

        return RiskEstimate(
            p_winner_changes=p_change,
            p_stays_current=p_stay,
            confidence=parser_confidence,
            slot_risks=slot_risks,
            model_version=self.model_version,
            reason_codes=reason_codes,
        )

    def fit_logistic_calibration(
        self,
        prefix_examples: list[PrefixFeatureVector],
        l2_reg: float = 1.0,
        lr: float = 0.05,
        epochs: int = 250,
    ) -> CalibratedLogisticWeights:
        """Fit L2-regularized logistic calibration layer on prefix examples (Section 9.4)."""
        valid = [ex for ex in prefix_examples if ex.label_winner_changes is not None]
        if not valid:
            weights = CalibratedLogisticWeights()
            self.calibration_weights = weights
            return weights

        dim = len(valid[0].to_numeric_features())
        # Initialize close to identity mapping on logit_hazard
        w = [0.0] * dim
        w[1] = 0.85

        n = float(len(valid))
        features = [ex.to_numeric_features() for ex in valid]
        labels = [float(ex.label_winner_changes or 0) for ex in valid]

        for _ in range(epochs):
            grad = [0.0] * dim
            for x, y in zip(features, labels):
                z = sum(wj * xj for wj, xj in zip(w, x))
                pred = _sigmoid(z)
                err = pred - y
                for j in range(dim):
                    grad[j] += err * x[j]
            for j in range(dim):
                reg_term = l2_reg * w[j] if j > 0 else 0.0
                w[j] -= lr * ((grad[j] / n) + (reg_term / n))

        # Compute Brier score
        brier_sum = 0.0
        for x, y in zip(features, labels):
            p = _sigmoid(sum(wj * xj for wj, xj in zip(w, x)))
            brier_sum += (p - y) ** 2
        brier = brier_sum / n

        req_ids = {ex.request_id for ex in valid}
        calibrated = CalibratedLogisticWeights(
            weights=[round(val, 6) for val in w],
            trained_on_requests=len(req_ids),
            cv_brier_score=round(brier, 5),
        )
        self.calibration_weights = calibrated
        self.model_version = "bayesian-hazard-calibrated-v1"
        return calibrated


def evaluate_brier_and_reliability(
    examples: list[PrefixFeatureVector],
    probabilities: list[float],
    num_bins: int = 5,
) -> dict[str, Any]:
    """Compute Brier score and reliability diagram bins for risk estimator validation (FR-10)."""
    if not examples or len(examples) != len(probabilities):
        return {"brier_score": 0.0, "bins": []}

    n = len(examples)
    brier = sum(
        (p - float(ex.label_winner_changes or 0)) ** 2
        for ex, p in zip(examples, probabilities)
    ) / n

    bins: list[dict[str, Any]] = []
    for b in range(num_bins):
        low = b / num_bins
        high = (b + 1) / num_bins
        in_bin = [
            (p, float(ex.label_winner_changes or 0))
            for ex, p in zip(examples, probabilities)
            if (low <= p < high) or (b == num_bins - 1 and low <= p <= high)
        ]
        if in_bin:
            avg_pred = sum(x[0] for x in in_bin) / len(in_bin)
            emp_rate = sum(x[1] for x in in_bin) / len(in_bin)
            bins.append(
                {
                    "bin_range": f"[{low:.2f}, {high:.2f}]",
                    "count": len(in_bin),
                    "mean_predicted_risk": round(avg_pred, 4),
                    "empirical_change_rate": round(emp_rate, 4),
                }
            )
    return {"brier_score": round(brier, 5), "sample_count": n, "bins": bins}
