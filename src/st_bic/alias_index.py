"""Slot-specific phrase tries and character tri-gram alias resolver (FR-02, FR-03)."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

from st_bic.constraints import Product
from st_bic.normalization import (
    compute_trigram_similarity,
    generate_char_trigrams,
    normalize_phrase,
)


@dataclass(frozen=True)
class AliasRecord:
    alias_id: str
    slot: str
    canonical_value: str
    normalized_alias: str
    tokens: tuple[str, ...]
    trigrams: frozenset[str]
    source: str  # "catalogue" or "curated"


@dataclass
class PhraseTrieNode:
    children: dict[str, PhraseTrieNode] = field(default_factory=dict)
    alias_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AliasMatch:
    slot: str
    canonical_value: str
    alias_text: str
    confidence: float
    match_type: str  # "exact_trie" or "trigram_fuzzy"
    token_length: int


class AliasIndex:
    """Maintains slot-scoped phrase tries and character tri-gram postings (FR-02, FR-03)."""

    SLOTS = ("category", "colour", "size", "brand")

    def __init__(
        self,
        min_similarity: float = 0.52,
        min_margin: float = 0.12,
        similarity_metric: str = "dice",
    ) -> None:
        self.min_similarity = min_similarity
        self.min_margin = min_margin
        self.similarity_metric = similarity_metric

        self.alias_registry: dict[str, AliasRecord] = {}
        self.phrase_tries: dict[str, PhraseTrieNode] = {s: PhraseTrieNode() for s in self.SLOTS}
        self.trigram_postings: dict[str, dict[str, set[str]]] = {s: {} for s in self.SLOTS}
        self._dedup_keys: set[tuple[str, str]] = set()
        self._max_phrase_len: int = 1

    @property
    def max_phrase_len(self) -> int:
        return self._max_phrase_len

    def register_alias(
        self,
        slot: str,
        canonical_value: str,
        alias_phrase: str,
        source: str = "catalogue",
    ) -> str | None:
        if slot not in self.SLOTS:
            raise ValueError(f"Unsupported alias slot: {slot}")
        norm_canonical = normalize_phrase(canonical_value)
        norm_alias = normalize_phrase(alias_phrase)
        if not norm_canonical or not norm_alias:
            return None

        dedup_key = (slot, norm_alias)
        if dedup_key in self._dedup_keys:
            # Find existing alias ID
            for aid, rec in self.alias_registry.items():
                if rec.slot == slot and rec.normalized_alias == norm_alias:
                    return aid
            return None

        self._dedup_keys.add(dedup_key)
        alias_id = f"{slot}:{len(self.alias_registry) + 1:04d}"
        tokens = tuple(norm_alias.split())
        if len(tokens) > self._max_phrase_len:
            self._max_phrase_len = len(tokens)

        grams = frozenset(generate_char_trigrams(norm_alias))
        record = AliasRecord(
            alias_id=alias_id,
            slot=slot,
            canonical_value=norm_canonical,
            normalized_alias=norm_alias,
            tokens=tokens,
            trigrams=grams,
            source=source,
        )
        self.alias_registry[alias_id] = record

        # Insert into slot phrase trie
        node = self.phrase_tries[slot]
        for tok in tokens:
            if tok not in node.children:
                node.children[tok] = PhraseTrieNode()
            node = node.children[tok]
        node.alias_ids.append(alias_id)

        # Populate character tri-gram postings for this slot
        slot_postings = self.trigram_postings[slot]
        for gram in grams:
            if gram not in slot_postings:
                slot_postings[gram] = set()
            slot_postings[gram].add(alias_id)

        return alias_id

    def build_from_catalogue_and_config(
        self,
        products: list[Product],
        aliases_path: str | Path | None = None,
    ) -> None:
        # 1. Register all canonical slot values observed in the catalogue
        observed_by_slot: dict[str, set[str]] = {s: set() for s in self.SLOTS}
        for prod in products:
            if prod.category:
                c = normalize_phrase(prod.category)
                observed_by_slot["category"].add(c)
                self.register_alias("category", c, c, source="catalogue")
                # Also register simple singular form if category ends with 's'
                if c.endswith("s") and len(c) > 3:
                    self.register_alias("category", c, c[:-1], source="catalogue")
            if prod.colour:
                col = normalize_phrase(prod.colour)
                observed_by_slot["colour"].add(col)
                self.register_alias("colour", col, col, source="catalogue")
            if prod.size:
                sz = normalize_phrase(prod.size)
                observed_by_slot["size"].add(sz)
                self.register_alias("size", sz, sz, source="catalogue")
            if prod.brand:
                brd = normalize_phrase(prod.brand)
                observed_by_slot["brand"].add(brd)
                self.register_alias("brand", brd, brd, source="catalogue")

        # 2. Register curated aliases if provided, mapping canonical target to the catalogue's form
        if aliases_path is not None:
            path = Path(aliases_path)
            if path.exists():
                with path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                for slot, mapping in data.items():
                    if slot not in self.SLOTS or not isinstance(mapping, dict):
                        continue
                    slot_obs = observed_by_slot[slot]
                    for canonical_val, variants in mapping.items():
                        norm_can = normalize_phrase(canonical_val)
                        # Resolve singular/plural or synonym canonical target against actual catalogue values
                        resolved_can = norm_can
                        if norm_can not in slot_obs:
                            if norm_can.endswith("s") and norm_can[:-1] in slot_obs:
                                resolved_can = norm_can[:-1]
                            elif (norm_can + "s") in slot_obs:
                                resolved_can = norm_can + "s"
                            elif norm_can == "navy" and "navy" not in slot_obs and "blue" in slot_obs:
                                resolved_can = "blue"
                            elif norm_can == "olive" and "olive" not in slot_obs and "green" in slot_obs:
                                resolved_can = "green"
                            elif not slot_obs:
                                resolved_can = norm_can
                            else:
                                # Keep only if at least one variant or canonical exists or slot is size
                                continue

                        self.register_alias(slot, resolved_can, norm_can, source="curated")
                        if isinstance(variants, list):
                            for var in variants:
                                self.register_alias(slot, resolved_can, str(var), source="curated")

    def match_longest_trie_prefix(
        self,
        tokens: list[str],
        start_idx: int = 0,
        allowed_slots: tuple[str, ...] | None = None,
    ) -> AliasMatch | None:
        """Find the longest exact phrase-trie match starting at start_idx across slots."""
        slots_to_check = allowed_slots or self.SLOTS
        best_match: AliasMatch | None = None

        for slot in slots_to_check:
            node = self.phrase_tries[slot]
            idx = start_idx
            while idx < len(tokens):
                tok = tokens[idx]
                if tok not in node.children:
                    break
                node = node.children[tok]
                idx += 1
                if node.alias_ids:
                    rec = self.alias_registry[node.alias_ids[0]]
                    span_len = idx - start_idx
                    if best_match is None or span_len > best_match.token_length:
                        best_match = AliasMatch(
                            slot=slot,
                            canonical_value=rec.canonical_value,
                            alias_text=rec.normalized_alias,
                            confidence=1.0,
                            match_type="exact_trie",
                            token_length=span_len,
                        )
        return best_match

    def has_strict_trie_prefix(
        self,
        tokens: list[str],
        allowed_slots: tuple[str, ...] | None = None,
    ) -> bool:
        """Return True if `tokens` is a proper prefix of a longer multi-word phrase in any trie."""
        if not tokens:
            return False
        slots_to_check = allowed_slots or self.SLOTS
        for slot in slots_to_check:
            node = self.phrase_tries[slot]
            matched = True
            for tok in tokens:
                if tok not in node.children:
                    matched = False
                    break
                node = node.children[tok]
            if matched and node.children:
                return True
        return False

    def resolve_fuzzy_trigram(
        self,
        phrase: str,
        allowed_slots: tuple[str, ...] | None = None,
    ) -> AliasMatch | None:
        """Resolve an approximate alias using slot-scoped character tri-gram postings (FR-03).

        Enforces both:
          1. score >= min_similarity
          2. (best_score - second_best_score) >= min_margin (across distinct canonical values)
        Note: Short numeric tokens or 1-2 character tokens are never fuzzy-matched to prevent
        digits like '8' from fuzzy-matching '9'.
        """
        norm = normalize_phrase(phrase)
        if len(norm) < 4 or any(ch.isdigit() for ch in norm):
            return None

        query_grams = generate_char_trigrams(norm)
        if not query_grams:
            return None

        slots_to_check = allowed_slots or self.SLOTS
        candidate_scores: dict[tuple[str, str], tuple[float, AliasRecord]] = {}

        for slot in slots_to_check:
            postings = self.trigram_postings[slot]
            candidate_alias_ids: set[str] = set()
            for gram in query_grams:
                if gram in postings:
                    candidate_alias_ids.update(postings[gram])

            for aid in candidate_alias_ids:
                rec = self.alias_registry[aid]
                score = compute_trigram_similarity(
                    query_grams,
                    set(rec.trigrams),
                    metric=self.similarity_metric,
                )
                key = (slot, rec.canonical_value)
                prev = candidate_scores.get(key)
                if prev is None or score > prev[0]:
                    candidate_scores[key] = (score, rec)

        if not candidate_scores:
            return None

        ranked = sorted(candidate_scores.values(), key=lambda x: (-x[0], x[1].alias_id))
        best_score, best_rec = ranked[0]
        second_score = ranked[1][0] if len(ranked) > 1 else 0.0

        if best_score < self.min_similarity:
            return None
        if len(ranked) > 1 and (best_score - second_score) < self.min_margin:
            return None

        # Avoid matching a long word (e.g. "relaxed") against a tiny 3-4 letter alias (e.g. "laal" or "red")
        len_ratio = min(len(norm), len(best_rec.normalized_alias)) / max(
            1, max(len(norm), len(best_rec.normalized_alias))
        )
        if len_ratio < 0.65:
            return None

        return AliasMatch(
            slot=best_rec.slot,
            canonical_value=best_rec.canonical_value,
            alias_text=best_rec.normalized_alias,
            confidence=round(min(0.95, best_score), 4),
            match_type="trigram_fuzzy",
            token_length=len(norm.split()),
        )
