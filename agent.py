"""Official Rezolve Competition Agent Adapter for ST-BIC (Phase 2).

Exposes the exact `Agent` interface expected by `evaluate.py`:
    class Agent:
        def __init__(self, tools): ...
        def start(self, request_id): ...
        def observe(self, word): ...
        def finish(self): ...

Strict Compliance Rules:
- Uses `self.tools.search(...)` for all official catalogue lookups and never bypasses search accounting.
- Never reads `dev.jsonl` or any evaluation ground-truth data at runtime.
- Adapts the modular ST-BIC engine (`src/st_bic/`) directly without duplicating parsing or commitment logic.
"""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

HERE = Path(__file__).resolve().parent
SRC_DIR = HERE / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from st_bic.constraints import StreamEvent
from st_bic.stream import STBICStreamEngine


class Agent:
    """ST-BIC Streaming Product-Selection Agent for Techfest AgentX Challenge 1."""

    # Fallback filter relaxation order (matches official BaselineAgent fallback hierarchy)
    _FALLBACK_DROP_ORDER = (None, "max_price", "size", "brand", "colour", "category")

    def __init__(self, tools: Any, catalogue_path: str | Path | None = None) -> None:
        self.tools = tools
        cat_file = Path(catalogue_path) if catalogue_path else (HERE / "catalogue.csv")
        aliases_file = HERE / "config" / "aliases.json"
        config_file = HERE / "config" / "default.toml"

        self.engine = STBICStreamEngine.from_paths(
            catalogue_path=cat_file,
            aliases_path=aliases_file,
            config_path=config_file,
        )

        # Build canonical casing lookup from catalogue so reported filters match gold casing ("Loomsy", "XS", etc.)
        self._canonical_brand_case: dict[str, str] = {}
        self._canonical_size_case: dict[str, str] = {}
        self._canonical_category_case: dict[str, str] = {}
        self._canonical_colour_case: dict[str, str] = {}
        for prod in self.engine.catalogue_report.products:
            raw = prod.raw or {}
            if prod.brand and raw.get("brand"):
                self._canonical_brand_case[prod.brand] = str(raw["brand"]).strip()
            if prod.size and raw.get("size"):
                self._canonical_size_case[prod.size] = str(raw["size"]).strip()
            if prod.category and raw.get("category"):
                self._canonical_category_case[prod.category] = str(raw["category"]).strip()
            if prod.colour and raw.get("colour"):
                self._canonical_colour_case[prod.colour] = str(raw["colour"]).strip()

        self.request_id: str = ""
        self.token_index: int = 0
        self.words: list[str] = []
        self.current_commit: str | None = None
        self.last_searched_signature: str | None = None
        self.last_search_top_sku: str | None = None

    def start(self, request_id: str) -> None:
        """Initialize per-request streaming state."""
        self.request_id = str(request_id)
        self.token_index = 0
        self.words.clear()
        self.current_commit = None
        self.last_searched_signature = None
        self.last_search_top_sku = None
        self.engine.start_request()

    def _build_official_filters(self) -> dict[str, Any]:
        """Convert active ST-BIC SlotState into the exact filter dict expected by search.py and evaluate.py."""
        st = self.engine.parser.slot_state
        cat = self._canonical_category_case.get(st.category, st.category) if st.category else None
        col = self._canonical_colour_case.get(st.colour, st.colour) if st.colour else None
        sz = self._canonical_size_case.get(st.size, st.size.upper()) if st.size else None
        brd = self._canonical_brand_case.get(st.brand, st.brand) if st.brand else None
        max_p = (
            int(round(st.budget.maximum))
            if (st.budget is not None and st.budget.maximum is not None)
            else None
        )
        return {
            "category": cat,
            "colour": col,
            "size": sz,
            "brand": brd,
            "max_price": max_p,
        }

    def _run_counted_official_search(self, filters: dict[str, Any]) -> str | None:
        """Execute a counted search through `self.tools.search(...)` and cache the signature."""
        query_text = " ".join(self.words)
        active_filters = {k: v for k, v in filters.items() if v is not None}
        hits = self.tools.search(query_text, active_filters, k=1)
        sig = self.engine.parser.slot_state.constraint_signature()
        self.last_searched_signature = sig
        if hits:
            self.last_search_top_sku = str(hits[0]["product_id"])
            return self.last_search_top_sku
        self.last_search_top_sku = None
        return None

    def observe(self, word: str) -> dict[str, Any] | None:
        """Process one incoming word incrementally."""
        idx = self.token_index
        self.token_index += 1
        self.words.append(word)

        ev = StreamEvent(
            request_id=self.request_id,
            token_index=idx,
            raw_token=word,
            is_end_of_stream=False,
        )
        decision, trace = self.engine.process_event(ev, baseline_wait_until_end=False)
        reported_filters = self._build_official_filters()
        conf = round(1.0 - (trace.p_winner_changes or 0.0), 4)

        if decision.action == "COMMIT" and self.current_commit is None:
            sku = self._run_counted_official_search(reported_filters)
            if sku is not None:
                self.current_commit = sku
                self.engine.commitment_gate.committed_sku = sku
                return {
                    "commit": sku,
                    "filters": reported_filters,
                    "confidence": conf,
                }

        # Always report current filter reading so evaluate.py can score filter_accuracy at the final word
        return {
            "filters": reported_filters,
            "confidence": conf,
        }

    def finish(self) -> str | None:
        """Finalize request at end-of-stream and verify against all parsed constraints."""
        # Flush any buffered multi-token phrase at end-of-stream
        self.engine.parser._consume_buffer(is_end_of_stream=True)
        st = self.engine.parser.slot_state
        final_sig = st.constraint_signature()
        final_filters = self._build_official_filters()

        # If we already ran an official counted search for this exact final constraint signature, reuse it!
        if (
            self.current_commit is not None
            and self.last_searched_signature == final_sig
            and self.last_search_top_sku is not None
        ):
            return self.last_search_top_sku

        # Otherwise run one counted search on the full final constraint state
        sku = self._run_counted_official_search(final_filters)
        if sku is not None:
            return sku

        # Progressive relaxation fallback only if strict filters returned 0 hits
        query_text = " ".join(self.words)
        working = {k: v for k, v in final_filters.items() if v is not None}
        for drop in self._FALLBACK_DROP_ORDER[1:]:
            if drop in working:
                working.pop(drop, None)
                hits = self.tools.search(query_text, working, k=1)
                if hits:
                    return str(hits[0]["product_id"])

        return self.current_commit
