"""Unit and integration tests for Milestones 2 & 3: Streaming parser, budget expressions, candidate intersections, and scope-aware corrections."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.alias_index import AliasIndex
from st_bic.candidates import CandidateEngine
from st_bic.catalogue import load_catalogue
from st_bic.indexes import CatalogueIndexes
from st_bic.parser import StreamingSlotParser
from st_bic.ranking import CandidateRanker
from st_bic.search_adapter import SearchAdapter


class TestMilestone2And3ParserAndCorrections(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.report = load_catalogue(ROOT / "tests" / "fixtures" / "synthetic_catalogue.csv")
        cls.indexes = CatalogueIndexes.build(cls.report.products)
        cls.alias_index = AliasIndex()
        cls.alias_index.build_from_catalogue_and_config(
            cls.report.products, ROOT / "config" / "aliases.json"
        )
        cls.candidate_engine = CandidateEngine(cls.indexes)

    def _stream_query(self, query: str) -> tuple[StreamingSlotParser, list[int]]:
        parser = StreamingSlotParser(self.alias_index)
        words = query.split()
        counts: list[int] = []
        for i, word in enumerate(words):
            is_eos = i == len(words) - 1
            parser.ingest_token(i, word, is_end_of_stream=is_eos)
            pool = self.candidate_engine.compute_candidates(parser.slot_state)
            counts.append(pool.candidate_count)
        return parser, counts

    def test_progressive_streaming_request(self) -> None:
        parser, counts = self._stream_query(
            "black running shoes size nine under two thousand from nike"
        )
        st = parser.slot_state
        self.assertEqual(st.colour, "black")
        self.assertEqual(st.category, "running shoes")
        self.assertEqual(st.size, "9")
        self.assertIsNotNone(st.budget)
        assert st.budget is not None
        self.assertEqual(st.budget.maximum, 2000.0)
        self.assertEqual(st.brand, "nike")

        pool = self.candidate_engine.compute_candidates(st)
        self.assertEqual(pool.candidates, {"SHO-001"})
        # Candidate pool must narrow monotonically on a standard progressive query
        self.assertGreater(counts[0], counts[-1])
        self.assertEqual(counts[-1], 1)

    def test_multiword_budget_buffering_does_not_emit_prematurely(self) -> None:
        parser = StreamingSlotParser(self.alias_index)
        words = ["black", "running", "shoes", "under", "two", "thousand"]
        for i, w in enumerate(words):
            res = parser.ingest_token(i, w, is_end_of_stream=(i == len(words) - 1))
            if w == "under":
                self.assertIsNone(parser.slot_state.budget)
                self.assertTrue(res.has_pending_buffer)
            if w == "two":
                # Must wait to see if "thousand" follows "two"!
                self.assertIsNone(parser.slot_state.budget)
                self.assertTrue(res.has_pending_buffer)
        self.assertIsNotNone(parser.slot_state.budget)
        assert parser.slot_state.budget is not None
        self.assertEqual(parser.slot_state.budget.maximum, 2000.0)

    def test_between_and_shorthand_budgets(self) -> None:
        parser, _ = self._stream_query("nike black running shoes size 9 between 2000 and 2600")
        bgt = parser.slot_state.budget
        self.assertIsNotNone(bgt)
        assert bgt is not None
        self.assertEqual(bgt.minimum, 2000.0)
        self.assertEqual(bgt.maximum, 2600.0)
        pool = self.candidate_engine.compute_candidates(parser.slot_state)
        self.assertEqual(pool.candidates, {"SHO-002"})

        parser2, _ = self._stream_query("adidas black running shoes size ten under 2k")
        self.assertIsNotNone(parser2.slot_state.budget)
        assert parser2.slot_state.budget is not None
        self.assertEqual(parser2.slot_state.budget.maximum, 2000.0)
        pool2 = self.candidate_engine.compute_candidates(parser2.slot_state)
        self.assertEqual(pool2.candidates, {"SHO-004"})

    def test_colour_correction_preserves_other_slots(self) -> None:
        # "black running shoes — no wait, white running shoes size nine under 2000 from nike"
        parser, _ = self._stream_query(
            "black running shoes — no wait, white running shoes size nine under 2000 from nike"
        )
        st = parser.slot_state
        self.assertEqual(st.colour, "white")
        self.assertEqual(st.category, "running shoes")
        self.assertEqual(st.size, "9")
        self.assertEqual(st.brand, "nike")
        pool = self.candidate_engine.compute_candidates(st)
        self.assertEqual(pool.candidates, {"SHO-005"})

        # Check operation log recorded REPLACE on colour
        replace_ops = [op for op in parser.operation_log if op.op_type == "REPLACE" and op.slot == "colour"]
        self.assertEqual(len(replace_ops), 1)
        self.assertEqual(replace_ops[0].old_value, "black")
        self.assertEqual(replace_ops[0].new_value, "white")

    def test_brand_correction_scratch_that(self) -> None:
        parser, _ = self._stream_query(
            "nike sneakers, scratch that, adidas white sneakers size nine under two thousand"
        )
        st = parser.slot_state
        self.assertEqual(st.brand, "adidas")
        self.assertEqual(st.category, "sneakers")
        self.assertEqual(st.colour, "white")
        pool = self.candidate_engine.compute_candidates(st)
        self.assertEqual(pool.candidates, {"SNK-002"})

    def test_category_correction_actually_make_it(self) -> None:
        parser, _ = self._stream_query(
            "formal shirt, actually make it casual shirt in blue size medium from levis under 1200"
        )
        st = parser.slot_state
        self.assertEqual(st.category, "casual shirt")
        self.assertEqual(st.colour, "blue")
        self.assertEqual(st.size, "m")
        self.assertEqual(st.brand, "levis")
        pool = self.candidate_engine.compute_candidates(st)
        self.assertEqual(pool.candidates, {"CSH-001"})

    def test_slot_removal_forget_the_size(self) -> None:
        parser, _ = self._stream_query(
            "nike black running shoes size nine forget the size under 2000"
        )
        st = parser.slot_state
        self.assertIsNone(st.size)
        self.assertEqual(st.brand, "nike")
        self.assertEqual(st.colour, "black")
        self.assertEqual(st.category, "running shoes")
        pool = self.candidate_engine.compute_candidates(st)
        # Both SHO-001 (size 9, 1800) and SHO-003 (size 8, 1750) match when size is removed!
        self.assertEqual(pool.candidates, {"SHO-001", "SHO-003"})

    def test_negation_not_running_shoes(self) -> None:
        parser, _ = self._stream_query(
            "not running shoes formal shoes in black size nine from zara under 2700"
        )
        st = parser.slot_state
        self.assertEqual(st.category, "formal shoes")
        self.assertIn("running shoes", st.negated_values.get("category", set()))
        pool = self.candidate_engine.compute_candidates(st)
        self.assertEqual(pool.candidates, {"FRM-001"})

    def test_deterministic_ranking(self) -> None:
        adapter = SearchAdapter(self.indexes)
        ranker = CandidateRanker(adapter, top_k=5)
        parser, _ = self._stream_query("nike black running shoes")
        pool = self.candidate_engine.compute_candidates(parser.slot_state)
        out1 = ranker.rank(parser.slot_state, pool.candidates)
        out2 = ranker.rank(parser.slot_state, pool.candidates)
        self.assertIsNotNone(out1.winner)
        assert out1.winner is not None and out2.winner is not None
        self.assertEqual(out1.winner.sku, out2.winner.sku)
        self.assertEqual([c.sku for c in out1.top_k], [c.sku for c in out2.top_k])


if __name__ == "__main__":
    unittest.main()
