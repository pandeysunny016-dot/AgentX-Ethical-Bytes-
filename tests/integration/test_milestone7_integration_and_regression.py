"""Integration and regression tests for Milestone 7 (Section 12.2, 12.3)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.evaluator_adapter import resolve_starter_files
from st_bic.stream import STBICStreamEngine


class TestMilestone7IntegrationAndRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cat_path = ROOT / "tests" / "fixtures" / "synthetic_catalogue.csv"
        cls.dev_path = ROOT / "tests" / "fixtures" / "synthetic_dev.jsonl"
        cls.is_synthetic = True
        cls.aliases_path = ROOT / "config" / "aliases.json"
        cls.config_path = ROOT / "config" / "default.toml"

    def _new_engine(self) -> STBICStreamEngine:
        return STBICStreamEngine.from_paths(
            catalogue_path=self.cat_path,
            aliases_path=self.aliases_path,
            config_path=self.config_path,
        )

    def test_late_budget_and_late_size_narrowing(self) -> None:
        """Section 12.2: Category and colour arrive first, prefetched early, then late size/budget narrows pool."""
        eng = self._new_engine()
        # Under "nike black running shoes size nine", SHO-001 (1800) and SHO-002 (2400) both match.
        # Only when "between 2200 and 2500" arrives at the end is SHO-002 selected!
        out = eng.run_request(
            "LATE-BGT-1",
            "nike black running shoes size nine between 2200 and 2500",
        )
        self.assertEqual(out.selected_sku, "SHO-002")
        self.assertEqual(out.final_candidate_count, 1)

        # Late size narrowing: "nike black running shoes under 2000 size eight" -> SHO-003 (not SHO-001 which is size 9)
        out2 = eng.run_request(
            "LATE-SZ-1",
            "nike black running shoes under 2000 size eight",
        )
        self.assertEqual(out2.selected_sku, "SHO-003")

    def test_empty_candidate_pool_handled_safely(self) -> None:
        """Section 12.2: Empty candidate pool must never crash or emit an invalid commit."""
        eng = self._new_engine()
        out = eng.run_request(
            "EMPTY-1",
            "garmin yellow formal shirt size small under 100",
        )
        self.assertEqual(out.final_candidate_count, 0)
        self.assertIsNone(out.selected_sku)
        self.assertFalse(out.committed_early)

    def test_unknown_phrases_do_not_corrupt_known_slots(self) -> None:
        """Section 12.2: Unknown descriptive phrases must not overwrite or clear already-parsed slots."""
        eng = self._new_engine()
        out = eng.run_request(
            "UNK-1",
            "black running shoes size nine under two thousand from nike super ultra breathable mesh",
        )
        self.assertEqual(out.selected_sku, "SHO-001")
        self.assertEqual(out.final_slots["colour"], "black")
        self.assertEqual(out.final_slots["category"], "running shoes")
        self.assertEqual(out.final_slots["size"], "9")
        self.assertEqual(out.final_slots["brand"], "nike")

    def test_concurrent_requests_state_isolation(self) -> None:
        """Section 12.2: Concurrent engine instances sharing read-only catalogue/alias indexes must never leak state."""
        base_eng = self._new_engine()

        queries = [
            ("CONC-1", "black running shoes size nine under two thousand from nike", "SHO-001"),
            ("CONC-2", "black running shoes no wait white running shoes size nine under 2000 from nike", "SHO-005"),
            ("CONC-3", "nike sneakers scratch that adidas white sneakers size nine under two thousand", "SNK-002"),
            ("CONC-4", "garmin black smartwatch one size under 4600", "WTC-001"),
        ]

        def worker(item: tuple[str, str, str]) -> tuple[str, str | None, str]:
            req_id, q, expected = item
            # Construct lightweight per-request engine sharing read-only catalogue & alias indexes
            local_eng = STBICStreamEngine(
                catalogue_report=base_eng.catalogue_report,
                indexes=base_eng.indexes,
                alias_index=base_eng.alias_index,
                config=base_eng.config,
            )
            res = local_eng.run_request(req_id, q)
            return req_id, res.selected_sku, expected

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(worker, queries * 5))

        for req_id, got, expected in results:
            self.assertEqual(got, expected, f"Failed concurrent isolation on {req_id}")


if __name__ == "__main__":
    unittest.main()
