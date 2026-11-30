"""Unit tests for Milestones 4 & 5: Speculative prefetch cache and Bayesian risk estimator."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.alias_index import AliasIndex
from st_bic.candidates import CandidateEngine
from st_bic.catalogue import load_catalogue
from st_bic.constraints import BudgetConstraint, SlotState
from st_bic.indexes import CatalogueIndexes
from st_bic.prefetch import SpeculativePrefetchManager
from st_bic.ranking import CandidateRanker
from st_bic.risk import BayesianIntentRiskEstimator
from st_bic.search_adapter import SearchAdapter


class TestMilestone4And5PrefetchAndRisk(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.report = load_catalogue(ROOT / "tests" / "fixtures" / "synthetic_catalogue.csv")
        cls.indexes = CatalogueIndexes.build(cls.report.products)
        cls.alias_index = AliasIndex()
        cls.alias_index.build_from_catalogue_and_config(
            cls.report.products, ROOT / "config" / "aliases.json"
        )
        cls.candidate_engine = CandidateEngine(cls.indexes)

    def test_prefetch_trigger_and_duplicate_suppression(self) -> None:
        adapter = SearchAdapter(self.indexes)
        ranker = CandidateRanker(adapter, top_k=5)
        prefetch = SpeculativePrefetchManager(
            ranker, candidate_trigger_threshold=25, max_searches_per_request=8
        )

        # 1. Unconstrained state (62 products > 25): should skip prefetch
        st = SlotState()
        pool0 = self.candidate_engine.compute_candidates(st)
        rep0 = prefetch.maybe_prefetch(st, pool0.candidates, token_index=0)
        self.assertEqual(rep0.status, "SKIPPED_POOL_LARGE")
        self.assertEqual(prefetch.searches_executed, 0)

        # 2. Category = running shoes (12 products <= 25): should start prefetch
        st.set_slot("category", "running shoes", 1.0, (0, 1), "running shoes")
        pool1 = self.candidate_engine.compute_candidates(st)
        rep1 = prefetch.maybe_prefetch(st, pool1.candidates, token_index=1)
        self.assertEqual(rep1.status, "PREFETCH_STARTED")
        self.assertEqual(prefetch.searches_executed, 1)
        self.assertIsNotNone(rep1.entry)

        # 3. Next token is a stopword ("please") -> constraint signature unchanged -> CACHE_HIT
        rep2 = prefetch.maybe_prefetch(st, pool1.candidates, token_index=2)
        self.assertEqual(rep2.status, "CACHE_HIT")
        self.assertEqual(prefetch.searches_executed, 1)
        self.assertEqual(prefetch.duplicate_avoided, 1)

    def test_stale_prefetch_result_rejection(self) -> None:
        """FR-09 Acceptance: An older prefetch finishing after a newer state version must never overwrite the cache."""
        adapter = SearchAdapter(self.indexes)
        ranker = CandidateRanker(adapter, top_k=5)
        prefetch = SpeculativePrefetchManager(ranker)

        st_old = SlotState()
        st_old.set_slot("category", "running shoes", 1.0, (0, 1), "running shoes")
        st_old.set_slot("colour", "black", 1.0, (2, 2), "black")
        old_version = st_old.state_version
        old_pool = self.candidate_engine.compute_candidates(st_old)
        old_outcome = ranker.rank(st_old, old_pool.candidates)

        # Now user corrects colour to "white" -> state_version increments!
        st_new = st_old.clone()
        st_new.set_slot("colour", "white", 1.0, (4, 4), "white")
        new_pool = self.candidate_engine.compute_candidates(st_new)
        rep_new = prefetch.maybe_prefetch(st_new, new_pool.candidates, token_index=4)
        self.assertEqual(rep_new.status, "PREFETCH_STARTED")
        assert prefetch.latest_valid_entry is not None
        # Official search.py tie-breaking ranks cheapest matching SKU first (SHO-012 @ 1500 < SHO-005 @ 1850)
        self.assertEqual(prefetch.latest_valid_entry.ranking_outcome.winner.sku, "SHO-012")

        # Now simulate the slow job from `old_version` completing late
        published = prefetch.publish_result(
            launched_version=old_version,
            constraint_signature=st_old.constraint_signature(),
            outcome=old_outcome,
            token_index=2,
        )
        self.assertIsNone(published)
        self.assertEqual(prefetch.stale_discarded, 1)
        # Current valid cache entry must still be the white shoe (SHO-012), NOT the stale black shoe!
        self.assertEqual(prefetch.latest_valid_entry.ranking_outcome.winner.sku, "SHO-012")

    def test_risk_estimator_single_candidate_is_not_zero_risk(self) -> None:
        """FR-10 Acceptance: A 1-SKU candidate pool must NOT have zero risk when unfilled slots remain."""
        risk_est = BayesianIntentRiskEstimator(self.indexes)

        # Suppose only category + colour + brand are known and happen to yield 1 SKU (e.g. FRM-003: hm black formal shoes size 8 price 1950)
        st = SlotState()
        st.set_slot("category", "formal shoes", 1.0, (0, 1), "formal shoes")
        st.set_slot("colour", "black", 1.0, (2, 2), "black")
        st.set_slot("brand", "hm", 1.0, (3, 3), "hm")
        pool = self.candidate_engine.compute_candidates(st)
        self.assertEqual(len(pool.candidates), 1)
        winner = self.indexes.sku_to_product["FRM-003"]

        # Size and budget are still unfilled! Risk must be strictly > 0.05
        est_partial = risk_est.estimate_risk(
            request_id="TEST-1",
            token_index=3,
            slot_state=st,
            candidate_skus=pool.candidates,
            winner=winner,
        )
        self.assertGreater(est_partial.p_winner_changes, 0.05)
        self.assertGreater(est_partial.slot_risks["size"], 0.0)
        self.assertGreater(est_partial.slot_risks["budget"], 0.0)

        # Once size and budget ARE filled and match FRM-003, risk drops near zero
        st.set_slot("size", "8", 1.0, (4, 5), "size 8")
        st.set_slot("budget", BudgetConstraint(maximum=2000.0), 1.0, (6, 7), "under 2000")
        est_full = risk_est.estimate_risk(
            request_id="TEST-1",
            token_index=7,
            slot_state=st,
            candidate_skus=pool.candidates,
            winner=winner,
        )
        self.assertLess(est_full.p_winner_changes, est_partial.p_winner_changes)
        self.assertLessEqual(est_full.p_winner_changes, 0.02)


if __name__ == "__main__":
    unittest.main()
