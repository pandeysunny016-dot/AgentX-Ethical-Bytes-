"""Evaluator contract and end-to-end stream tests for Milestone 6."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.evaluator_adapter import (
    evaluate_requests,
    generate_prefix_training_examples,
    load_dev_requests,
    resolve_starter_files,
)
from st_bic.stream import STBICStreamEngine


class TestEvaluatorContractAndMilestone6(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cat_path, cls.dev_path, cls.is_synthetic = resolve_starter_files(ROOT)
        cls.requests = load_dev_requests(cls.dev_path)
        cls.engine = STBICStreamEngine.from_paths(
            catalogue_path=cls.cat_path,
            aliases_path=ROOT / "config" / "aliases.json",
            config_path=ROOT / "config" / "default.toml",
        )
        cls.engine.risk_estimator.fit_priors_from_dev_requests(cls.requests)

    def test_baseline_vs_st_bic_on_fixtures(self) -> None:
        base_summary, _ = evaluate_requests(
            self.engine,
            self.requests,
            is_synthetic_fixture=self.is_synthetic,
            baseline_wait_until_end=True,
        )
        st_summary, _ = evaluate_requests(
            self.engine,
            self.requests,
            is_synthetic_fixture=self.is_synthetic,
            baseline_wait_until_end=False,
        )

        # 1. Both baseline and ST-BIC must achieve accuracy >= baseline accuracy
        self.assertEqual(base_summary.accuracy, 1.0)
        self.assertGreaterEqual(st_summary.accuracy, base_summary.accuracy)

        # 2. Zero wrong commits on the development benchmark
        self.assertEqual(st_summary.wrong_commits, 0)

        # 3. ST-BIC must achieve strictly better earliness (mean_words_saved > 0) than wait-until-end baseline (0)
        self.assertEqual(base_summary.mean_words_saved, 0.0)
        self.assertGreater(st_summary.mean_words_saved, 1.0)
        self.assertGreater(st_summary.early_commit_count, 0)

        # 4. Corrections must succeed 100%
        self.assertEqual(st_summary.correction_success_rate, 1.0)

    def test_query_level_calibration_without_leakage(self) -> None:
        # Split requests 80/20 by request_id (never splitting prefixes of the same request!)
        split_idx = int(len(self.requests) * 0.8)
        train_reqs = self.requests[:split_idx]
        val_reqs = self.requests[split_idx:]

        train_ids = {r["request_id"] for r in train_reqs}
        val_ids = {r["request_id"] for r in val_reqs}
        self.assertEqual(len(train_ids & val_ids), 0)

        train_examples = generate_prefix_training_examples(self.engine, train_reqs)
        weights = self.engine.risk_estimator.fit_logistic_calibration(train_examples)
        self.assertIsNotNone(weights.cv_brier_score)
        assert weights.cv_brier_score is not None
        self.assertLess(weights.cv_brier_score, 0.25)

        val_summary, _ = evaluate_requests(
            self.engine,
            val_reqs,
            is_synthetic_fixture=self.is_synthetic,
            baseline_wait_until_end=False,
        )
        self.assertEqual(val_summary.wrong_commits, 0)
        self.assertEqual(val_summary.accuracy, 1.0)


if __name__ == "__main__":
    unittest.main()
