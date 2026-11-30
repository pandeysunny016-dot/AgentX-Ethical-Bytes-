"""Unit tests for Milestone 1: Catalogue loader, normalization, phrase tries, and tri-gram indexes."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.alias_index import AliasIndex
from st_bic.catalogue import CatalogueValidationError, load_catalogue
from st_bic.constraints import BudgetConstraint
from st_bic.indexes import CatalogueIndexes
from st_bic.normalization import (
    compute_trigram_similarity,
    generate_char_trigrams,
    normalize_phrase,
    normalize_token,
    parse_number_tokens,
)


class TestMilestone1CatalogueAndIndexes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture_cat = ROOT / "tests" / "fixtures" / "synthetic_catalogue.csv"
        cls.aliases_path = ROOT / "config" / "aliases.json"
        cls.report = load_catalogue(cls.fixture_cat)
        cls.indexes = CatalogueIndexes.build(cls.report.products)
        cls.alias_index = AliasIndex(min_similarity=0.52, min_margin=0.12)
        cls.alias_index.build_from_catalogue_and_config(cls.report.products, cls.aliases_path)

    def test_catalogue_loading_and_validation(self) -> None:
        self.assertEqual(len(self.report.products), 62)
        self.assertEqual(len(self.report.malformed_rows), 0)
        self.assertTrue(self.report.is_synthetic)
        self.assertIn("SHO-001", self.report.sku_to_product)
        p = self.report.sku_to_product["SHO-001"]
        self.assertEqual(p.category, "running shoes")
        self.assertEqual(p.colour, "black")
        self.assertEqual(p.size, "9")
        self.assertEqual(p.price, 1800.0)
        self.assertEqual(p.brand, "nike")

    def test_malformed_and_missing_catalogue_handling(self) -> None:
        with self.assertRaises(CatalogueValidationError):
            load_catalogue(ROOT / "tests" / "fixtures" / "nonexistent.csv")

        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as tmp:
            tmp.write("sku,category,colour,size,price,brand\n")
            tmp.write("SKU-1,shoes,black,9,1500,nike\n")
            tmp.write("SKU-1,shoes,white,9,1600,nike\n")  # Duplicate SKU
            tmp.write(",shoes,red,8,1200,puma\n")  # Empty SKU
            tmp.write("SKU-2,shoes,blue,8,not_a_price,puma\n")  # Bad price
            tmp_path = Path(tmp.name)

        try:
            rep = load_catalogue(tmp_path)
            self.assertEqual(len(rep.products), 1)
            self.assertEqual(len(rep.malformed_rows), 3)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_index_vs_direct_scan_equivalence(self) -> None:
        # Check every category, colour, size, and brand in the index against direct scan
        for cat, skus in self.indexes.category_index.items():
            self.assertEqual(skus, self.indexes.direct_scan_reference(category=cat))
        for col, skus in self.indexes.colour_index.items():
            self.assertEqual(skus, self.indexes.direct_scan_reference(colour=col))
        for sz, skus in self.indexes.size_index.items():
            self.assertEqual(skus, self.indexes.direct_scan_reference(size=sz))
        for brd, skus in self.indexes.brand_index.items():
            self.assertEqual(skus, self.indexes.direct_scan_reference(brand=brd))

        # Combination with budget
        bgt = BudgetConstraint(maximum=2000.0, include_maximum=False)
        indexed = (
            self.indexes.category_index["running shoes"]
            & self.indexes.colour_index["black"]
            & self.indexes.size_index["9"]
            & {s for s, p in self.indexes.sku_to_product.items() if bgt.matches(p.price)}
        )
        direct = self.indexes.direct_scan_reference(
            category="running shoes", colour="black", size="9", budget=bgt
        )
        self.assertEqual(indexed, direct)
        self.assertEqual(indexed, {"SHO-001"})

    def test_normalization_and_number_parsing(self) -> None:
        self.assertEqual(normalize_token("  Running-Shoes, "), "running-shoes")
        self.assertEqual(normalize_phrase("Black — No Wait, WHITE!"), "black no wait white")
        self.assertEqual(parse_number_tokens(["two", "thousand"]), 2000.0)
        self.assertEqual(parse_number_tokens(["2k"]), 2000.0)
        self.assertEqual(parse_number_tokens(["1,500"]), 1500.0)
        self.assertEqual(parse_number_tokens(["one", "thousand", "five", "hundred"]), 1500.0)
        self.assertEqual(parse_number_tokens(["nine"]), 9.0)
        self.assertIsNone(parse_number_tokens(["running"]))

    def test_phrase_trie_lookup_and_aliases(self) -> None:
        tokens = ["running", "shoes", "size", "nine"]
        m = self.alias_index.match_longest_trie_prefix(tokens, start_idx=0)
        self.assertIsNotNone(m)
        assert m is not None
        self.assertEqual(m.slot, "category")
        self.assertEqual(m.canonical_value, "running shoes")
        self.assertEqual(m.token_length, 2)

        # Hindi / code-mixed alias check ("kala" -> "black", "safed" -> "white")
        m_hi = self.alias_index.match_longest_trie_prefix(["kala"], start_idx=0)
        self.assertIsNotNone(m_hi)
        assert m_hi is not None
        self.assertEqual(m_hi.slot, "colour")
        self.assertEqual(m_hi.canonical_value, "black")

    def test_trigram_fuzzy_retrieval_and_margin_rejection(self) -> None:
        # Typo "addidas" or "adiddas" or "runing shoes"
        m_typo = self.alias_index.resolve_fuzzy_trigram("runing shoes")
        self.assertIsNotNone(m_typo)
        assert m_typo is not None
        self.assertEqual(m_typo.slot, "category")
        self.assertEqual(m_typo.canonical_value, "running shoes")

        # Ambiguous / unrelated nonsense word must be rejected (return None)
        self.assertIsNone(self.alias_index.resolve_fuzzy_trigram("xyzqwerty"))
        # Short numbers must never fuzzy match
        self.assertIsNone(self.alias_index.resolve_fuzzy_trigram("8"))

        # Verify Dice similarity math
        g1 = generate_char_trigrams("nike")
        g2 = generate_char_trigrams("nike")
        self.assertAlmostEqual(compute_trigram_similarity(g1, g2), 1.0)


if __name__ == "__main__":
    unittest.main()
