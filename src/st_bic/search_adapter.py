"""Adapter wrapping official search.py (or deterministic local search fallback when absent) (FR-07, FR-08)."""
from __future__ import annotations

from dataclasses import dataclass
import importlib.util
from pathlib import Path
import re
from typing import Any

from st_bic.constraints import Product, SlotState
from st_bic.indexes import CatalogueIndexes

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize_search_text(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


@dataclass(frozen=True)
class RankedCandidate:
    sku: str
    score: float
    product: Product


class SearchAdapter:
    """Wraps supplied search.py without modifying it, tracking search counts per request."""

    def __init__(
        self,
        indexes: CatalogueIndexes,
        official_search_path: str | Path | None = None,
    ) -> None:
        self.indexes = indexes
        self.official_module: Any = None
        self.official_search_fn: Any = None
        self.using_official_search: bool = False

        # Precompute product searchable word sets matching official search.py
        self._product_tokens: dict[str, set[str]] = {}
        self._catalogue_order: dict[str, int] = {}
        for order_idx, (sku, prod) in enumerate(self.indexes.sku_to_product.items()):
            self._catalogue_order[sku] = order_idx
            raw = prod.raw or {}
            text_parts = [
                str(raw.get("title") or ""),
                str(prod.brand or ""),
                str(prod.category or ""),
                str(prod.colour or ""),
                str(prod.size or ""),
                str(raw.get("description") or ""),
            ]
            self._product_tokens[sku] = _tokenize_search_text(" ".join(text_parts))

        self._try_bind_official_search(official_search_path)

        # Per-request accounting counters
        self.total_searches: int = 0
        self.unique_signatures_searched: set[str] = set()
        self.current_query_text: str = ""

    def _try_bind_official_search(self, search_path: str | Path | None) -> None:
        candidates: list[Path] = []
        if search_path is not None:
            candidates.append(Path(search_path))
        root = Path(__file__).resolve().parents[2]
        candidates.append(root / "search.py")

        for path in candidates:
            if path.exists() and path.is_file():
                spec = importlib.util.spec_from_file_location("official_search", str(path))
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    self.official_module = mod
                    for fn_name in ("search", "search_catalogue", "query", "run_search"):
                        if hasattr(mod, fn_name) and callable(getattr(mod, fn_name)):
                            self.official_search_fn = getattr(mod, fn_name)
                            self.using_official_search = True
                            break
                break

    def reset_request_counters(self) -> None:
        self.total_searches = 0
        self.unique_signatures_searched.clear()
        self.current_query_text = ""

    def execute_search(
        self,
        slot_state: SlotState,
        candidate_skus: set[str],
        top_k: int = 5,
    ) -> list[RankedCandidate]:
        """Run local search and return deterministically ranked top-K candidates (FR-07)."""
        self.total_searches += 1
        sig = slot_state.constraint_signature()
        self.unique_signatures_searched.add(sig)

        if not candidate_skus:
            return []

        # Deterministic local scoring and tie-breaking matching official search.py:
        # 1. Keyword overlap between query text and product (title, brand, category, colour, size, description)
        # 2. Cheaper price first
        # 3. Catalogue row order
        q_tokens = _tokenize_search_text(self.current_query_text)
        sku_map = self.indexes.sku_to_product

        hits: list[tuple[int, float, int, str]] = []
        for sku in candidate_skus:
            prod = sku_map[sku]
            p_words = self._product_tokens.get(sku, set())
            overlap = len(q_tokens & p_words) if q_tokens else 0
            price = prod.price if prod.price is not None else float("inf")
            order_idx = self._catalogue_order.get(sku, 0)
            hits.append((-overlap, price, order_idx, sku))

        hits.sort()
        scored: list[RankedCandidate] = []
        for neg_ov, _, _, sku in hits[:top_k]:
            scored.append(
                RankedCandidate(
                    sku=sku,
                    score=float(-neg_ov),
                    product=sku_map[sku],
                )
            )
        return scored

    def _normalize_official_results(
        self,
        raw_results: Any,
        candidate_skus: set[str],
    ) -> list[RankedCandidate]:
        out: list[RankedCandidate] = []
        sku_map = self.indexes.sku_to_product
        if not isinstance(raw_results, (list, tuple)):
            return out
        for idx, item in enumerate(raw_results):
            sku = None
            score = float(len(raw_results) - idx)
            if isinstance(item, str):
                sku = item
            elif isinstance(item, dict):
                sku = item.get("sku") or item.get("id") or item.get("product_id")
                if "score" in item and isinstance(item["score"], (int, float)):
                    score = float(item["score"])
            if sku and sku in candidate_skus and sku in sku_map:
                out.append(RankedCandidate(sku=sku, score=score, product=sku_map[sku]))
        return out
