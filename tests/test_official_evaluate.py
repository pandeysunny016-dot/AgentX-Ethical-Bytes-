"""Official Rezolve evaluator integration and correction-safety tests (Phase 7).

Explicitly tests the top-level `Agent` adapter against `evaluate.py`, `search.py`,
and `dev.jsonl`, kept separate from the synthetic fixtures in `tests/fixtures/`.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import Agent
import evaluate


class _MockTools:
    """Minimal tools stub matching evaluate.py's Tools interface."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict, int]] = []

    def search(self, query: str, filters: dict | None = None, k: int = 5):
        import search as official_search

        self.calls.append((query, dict(filters or {}), k))
        return official_search.search(query, filters or {}, k=k)


class TestOfficialEvaluateIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dev_path = ROOT / "dev.jsonl"
        if not cls.dev_path.exists():
            raise unittest.SkipTest("Official dev.jsonl not present in repository root")
        with cls.dev_path.open("r", encoding="utf-8") as f:
            cls.dev_requests = [json.loads(line) for line in f if line.strip()]

    def test_agent_interface_and_counted_search(self) -> None:
        tools = _MockTools()
        agent = Agent(tools)
        agent.start("unit-iface-1")
        words = ["show", "me", "Urbanyx", "black", "hoodie", "XXL", "below", "2500", "for", "office"]
        commits = []
        last_filters = None
        for idx, w in enumerate(words, 1):
            out = agent.observe(w)
            self.assertIsInstance(out, dict)
            if out.get("filters") is not None:
                last_filters = out["filters"]
            if out.get("commit"):
                commits.append((idx, out["commit"]))
        final_sku = agent.finish()
        self.assertIsNotNone(final_sku)
        self.assertGreaterEqual(len(tools.calls), 1)
        self.assertLessEqual(len(tools.calls), 2)
        self.assertEqual(last_filters["category"], "hoodies")
        self.assertEqual(last_filters["colour"], "black")
        self.assertEqual(last_filters["size"], "XXL")
        self.assertEqual(last_filters["brand"], "Urbanyx")
        self.assertEqual(last_filters["max_price"], 2500)

    def test_correction_and_code_mixed_safety_via_agent(self) -> None:
        """Verify corrections, code-mixed Hindi-English, and late constraints emit 0 wrong commits."""
        by_id = {r["id"]: r for r in self.dev_requests}
        sample_ids = [
            "dev-0003",  # size correction
            "dev-0040",  # size correction after full 5 slots
            "dev-0066",  # correction after full 5 slots
            "dev-0079",  # brand correction
            "dev-0119",  # colour correction
            "dev-0130",  # Hindi-English code-mixed correction ("nahi")
            "dev-0199",  # Hindi-English code-mixed brand correction ("matlab")
            "dev-0010",  # late constraint ("oh, and in blue")
        ]
        sample_reqs = [by_id[rid] for rid in sample_ids if rid in by_id]
        results, _ = evaluate.run(Agent, sample_reqs)
        for res in results:
            self.assertTrue(res["correct"], f"Failed accuracy on {res['id']}: {res}")
            self.assertEqual(res["wrong_commits"], 0, f"Wrong commit on {res['id']}: {res}")

    def test_full_official_dev_benchmark(self) -> None:
        """Run official evaluate.run(Agent, dev_requests) across all 300 requests."""
        results, per_word = evaluate.run(Agent, self.dev_requests)
        summary = evaluate.summarise(results)
        self.assertEqual(summary["requests"], 300)
        self.assertEqual(summary["accuracy"], 1.0)
        self.assertEqual(summary["wrong_commits"], 0)
        self.assertGreaterEqual(summary["score"], 44.0)
        self.assertLessEqual(summary["wasted"], 0.05)
        self.assertGreater(len(per_word), 0)

        facc_res = evaluate.filter_accuracy(results)
        self.assertIsNotNone(facc_res)
        _, facc = facc_res
        for k, v in facc.items():
            self.assertGreaterEqual(v, 0.98, f"Filter accuracy too low for {k}: {v}")


if __name__ == "__main__":
    unittest.main()
