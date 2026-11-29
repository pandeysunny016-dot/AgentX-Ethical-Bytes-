"""Streaming phrase and slot parser (FR-04, FR-06, FR-13, Section 9.2)."""
from __future__ import annotations

from dataclasses import dataclass, field

from st_bic.alias_index import AliasIndex
from st_bic.constraints import BudgetConstraint, SlotOperation, SlotState
from st_bic.corrections import (
    CORRECTION_MARKERS,
    REMOVAL_MARKERS,
    CorrectionContext,
    apply_slot_removal,
    apply_typed_slot_update,
)
from st_bic.normalization import (
    CURRENCY_WORDS,
    HINDI_HALF_PREFIXES,
    MULTIPLIER_WORDS,
    NUMBER_WORDS,
    normalize_token,
    parse_number_tokens,
)

UPPER_BUDGET_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("not", "more", "than"),
    ("no", "more", "than"),
    ("for", "under"),
    ("less", "than"),
    ("up", "to"),
    ("under",),
    ("below",),
    ("within",),
    ("max",),
    ("maximum",),
    ("upto",),
    ("budget",),
)

LOWER_BUDGET_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("more", "than"),
    ("at", "least"),
    ("above",),
    ("over",),
    ("minimum",),
    ("min",),
)

HINDI_BUDGET_POSTPOSITIONS: tuple[tuple[str, ...], ...] = (
    ("se", "kam"),
    ("ke", "andar"),
    ("ke", "neeche"),
    ("tak",),
)

STOPWORDS: set[str] = {
    "a",
    "an",
    "the",
    "for",
    "with",
    "in",
    "by",
    "from",
    "of",
    "to",
    "please",
    "want",
    "need",
    "looking",
    "show",
    "me",
    "buy",
    "get",
    "good",
    "pair",
    "some",
    "only",
    "brand",
    "uh",
    "um",
    "hmm",
    "like",
    "oh",
    "and",
    "also",
    "make",
    "sure",
    "it's",
    "its",
    "it",
    "has",
    "be",
    "one",
    "more",
    "thing",
    "if",
    "you",
    "have",
    "nothing",
    "too",
    "flashy",
    "thanks",
    "thank",
    "my",
    "brother",
    "dad",
    "wedding",
    "office",
    "gym",
    "gift",
    "this",
    "week",
    "hi",
    "hey",
    "do",
    "any",
    "can",
    "find",
    "i",
    "i'm",
    "im",
    "i'd",
    "id",
    "rupees",
    "rs",
    "mujhe",
    "mere",
    "liye",
    "chahiye",
    "dikhao",
    "na",
    "kya",
    "aapke",
    "paas",
    "milega",
    "hai",
    "ka",
    "wala",
    "aur",
    "haan",
    "baat",
    "bhaiya",
}


def first_token_needs_lookahead(tok: str) -> bool:
    """Return True if a matched token should wait 1 word for a more specific compound slot value.

    For example:
      - 'running', 'casual', 'formal', 'track', 'hooded', 'wrist', 'bag', 't', 'pair', 'extra', 'double', 'kesar'
        MUST wait for their second word ('shoes', 'pants', 'sweatshirt', 'watch', 'pack', 'shirt', 'large', 'loom').
      - 'navy', 'olive' already resolve to canonical 'navy' and 'olive' whether or not 'blue'/'green' follows!
      - 'blue' only becomes 'blue jeans' if 'jeans' follows, which will be parsed as category='jeans' on the next word anyway!
      - 'xs', 's', 'm', 'l', 'xl', 'xxl', 'small', 'medium', 'large' only extend to 'S size' (redundant 'size' suffix).
    """
    if tok in (
        "navy",
        "olive",
        "running",
        "jogging",
        "marathon",
        "casual",
        "formal",
        "dress",
        "office",
        "street",
        "track",
        "hooded",
        "pullover",
        "zip",
        "fleece",
        "oversized",
        "logo",
        "windcheater",
        "bomber",
        "winter",
        "rain",
        "puffer",
        "quilted",
        "bag",
        "laptop",
        "school",
        "travel",
        "baseball",
        "trucker",
        "corduroy",
        "washed",
        "wireless",
        "gaming",
        "wrist",
        "analog",
        "digital",
        "chronograph",
        "field",
        "minimal",
        "bifold",
        "trifold",
        "card",
        "t",
        "polo",
        "round",
        "linen",
        "oxford",
        "poplin",
        "mandarin",
        "pair",
        "pairs",
        "slim",
        "relaxed",
        "straight",
        "tapered",
        "skinny",
        "satin",
        "midi",
        "draped",
        "tiered",
        "halterneck",
        "printed",
        "silk",
        "pathani",
        "cotton",
        "chikankari",
        "extra",
        "double",
        "kesar",
        "wild",
        "h",
        "jet",
        "snow",
        "off",
        "royal",
        "sky",
        "dark",
        "light",
        "army",
        "military",
        "forest",
        "mint",
        "silver",
        "chocolate",
        "golden",
        "blush",
        "metallic",
        "daudne",
        "free",
        "one",
        "standard",
    ):
        return True
    return False


def _is_number_constituent(token: str) -> bool:
    if not token:
        return False
    clean = token.replace(",", "").replace(".", "").lstrip("₹$")
    if clean.isdigit():
        return True
    if clean.endswith("k") and clean[:-1].replace(".", "").isdigit():
        return True
    if token in NUMBER_WORDS or token in MULTIPLIER_WORDS or token in HINDI_HALF_PREFIXES:
        return True
    if token.rstrip(".") in CURRENCY_WORDS:
        return True
    return False


@dataclass
class ParseStepResult:
    token_index: int
    raw_token: str
    normalized_token: str
    operations: list[SlotOperation] = field(default_factory=list)
    has_pending_buffer: bool = False
    is_correction_pending: bool = False
    parser_confidence: float = 1.0
    unmatched_tokens: list[str] = field(default_factory=list)


class StreamingSlotParser:
    """Incremental token-by-token slot parser with lookahead buffer and correction state machine."""

    def __init__(
        self,
        alias_index: AliasIndex,
        default_include_minimum: bool = True,
        default_include_maximum: bool = True,
        around_tolerance_ratio: float = 0.10,
    ) -> None:
        self.alias_index = alias_index
        self.default_include_minimum = default_include_minimum
        self.default_include_maximum = default_include_maximum
        self.around_tolerance_ratio = around_tolerance_ratio

        self.slot_state = SlotState()
        self.correction_ctx = CorrectionContext()
        self.operation_log: list[SlotOperation] = []
        self.tokens: list[str] = []
        self.raw_tokens: list[str] = []
        self.cursor: int = 0
        self.unmatched_spans: list[tuple[int, str]] = []

    def reset(self) -> None:
        self.slot_state = SlotState()
        self.correction_ctx = CorrectionContext()
        self.operation_log.clear()
        self.tokens.clear()
        self.raw_tokens.clear()
        self.cursor = 0
        self.unmatched_spans.clear()

    def ingest_token(
        self,
        token_index: int,
        raw_token: str,
        is_end_of_stream: bool = False,
    ) -> ParseStepResult:
        norm = normalize_token(raw_token)
        self.raw_tokens.append(raw_token)
        if norm:
            self.tokens.append(norm)
        else:
            self.tokens.append("")

        ops_before = len(self.operation_log)
        self._consume_buffer(is_end_of_stream=is_end_of_stream)
        new_ops = self.operation_log[ops_before:]

        has_pending = self.cursor < len(self.tokens)
        is_corr_pending = self.correction_ctx.state in ("CORRECTION_PENDING", "NEGATION_PENDING")

        slot_confs = list(self.slot_state.confidence_by_slot.values())
        avg_conf = sum(slot_confs) / len(slot_confs) if slot_confs else 1.0
        if has_pending or is_corr_pending:
            avg_conf = min(avg_conf, 0.65)

        return ParseStepResult(
            token_index=token_index,
            raw_token=raw_token,
            normalized_token=norm,
            operations=new_ops,
            has_pending_buffer=has_pending,
            is_correction_pending=is_corr_pending,
            parser_confidence=round(avg_conf, 4),
            unmatched_tokens=[t for _, t in self.unmatched_spans],
        )

    def _consume_buffer(self, is_end_of_stream: bool) -> None:
        n = len(self.tokens)
        while self.cursor < n:
            tok = self.tokens[self.cursor]
            if not tok:
                self.cursor += 1
                continue

            remaining = self.tokens[self.cursor :]

            # 1. Check explicit slot removal phrases ("forget the size", "remove the budget", etc.)
            rem_matched = False
            for phrase_str, target_slot in REMOVAL_MARKERS:
                p_toks = tuple(phrase_str.split())
                if tuple(remaining[: len(p_toks)]) == p_toks:
                    span = (self.cursor, self.cursor + len(p_toks) - 1)
                    apply_slot_removal(
                        self.slot_state,
                        self.correction_ctx,
                        target_slot,
                        span,
                        phrase_str,
                        self.operation_log,
                    )
                    self.cursor += len(p_toks)
                    rem_matched = True
                    break
                if (
                    not is_end_of_stream
                    and len(remaining) < len(p_toks)
                    and p_toks[: len(remaining)] == tuple(remaining)
                ):
                    return
            if rem_matched:
                continue

            # 2. Check budget expressions BEFORE negation/correction so "not more than X" is parsed as budget!
            budget_status = self._try_parse_budget(remaining, is_end_of_stream)
            if budget_status == "WAIT":
                return
            if budget_status == "CONSUMED":
                continue

            # 3. Check negation marker ("not running shoes")
            if tok == "not":
                if not is_end_of_stream and len(remaining) == 1:
                    # Wait to see if "more than" follows "not"!
                    return
                self.correction_ctx.state = "NEGATION_PENDING"
                self.correction_ctx.marker_text = "not"
                self.correction_ctx.marker_span = (self.cursor, self.cursor)
                self.cursor += 1
                continue

            # 4. Check multi-token or single-token correction markers
            # ("wait, I meant", "sorry, I meant", "no, change that to", "no wait", "oops", "sorry", "actually", "nahi", "matlab", etc.)
            if not is_end_of_stream:
                is_marker_prefix = False
                for m_toks in CORRECTION_MARKERS:
                    if len(remaining) < len(m_toks) and m_toks[: len(remaining)] == tuple(remaining):
                        is_marker_prefix = True
                        break
                if is_marker_prefix:
                    return

            corr_matched = False
            for m_toks in CORRECTION_MARKERS:
                if tuple(remaining[: len(m_toks)]) == m_toks:
                    self.correction_ctx.state = "CORRECTION_PENDING"
                    self.correction_ctx.marker_text = " ".join(m_toks)
                    self.correction_ctx.marker_span = (
                        self.cursor,
                        self.cursor + len(m_toks) - 1,
                    )
                    self.cursor += len(m_toks)
                    corr_matched = True
                    break
            if corr_matched:
                continue

            # 5. Check explicit size prefix/suffix ("size nine", "size 10", "UK 9", "9 UK", "waist 32", "32 waist", "das number")
            size_status = self._try_parse_explicit_size(remaining, is_end_of_stream)
            if size_status == "WAIT":
                return
            if size_status == "CONSUMED":
                continue

            # 6. Check Hindi postpositional budget ("2000 tak", "saadhe teen hazaar tak", "pandrah sau se kam", "satrah sau ke andar")
            hi_budget_status = self._try_parse_hindi_postposition_budget(remaining, is_end_of_stream)
            if hi_budget_status == "WAIT":
                return
            if hi_budget_status == "CONSUMED":
                continue

            # 7. Check phrase-trie exact matches (category, colour, brand, size)
            if (
                not is_end_of_stream
                and tok not in ("a", "an", "the")
                and len(remaining) < self.alias_index.max_phrase_len
            ):
                if self.alias_index.has_strict_trie_prefix(remaining):
                    # If we already have a complete 1-token exact match right here (e.g. "blue", "XS", "small"),
                    # only wait for lookahead when it can form a multi-word colour ("navy blue", "olive green")
                    # or multi-word category ("running shoes", "track pants", "casual shirt", etc.) or brand ("kesar loom").
                    can_extend_immediately = first_token_needs_lookahead(tok)
                    if can_extend_immediately:
                        return

            trie_match = self.alias_index.match_longest_trie_prefix(
                self.tokens, start_idx=self.cursor
            )
            if trie_match is not None:
                consumed = trie_match.token_length
                # If size match is followed immediately by redundant word "size" (e.g. "M size", "L size", "XXL size"), consume it
                if (
                    trie_match.slot == "size"
                    and (self.cursor + consumed) < len(self.tokens)
                    and self.tokens[self.cursor + consumed] == "size"
                ):
                    consumed += 1
                span = (self.cursor, self.cursor + consumed - 1)
                apply_typed_slot_update(
                    self.slot_state,
                    self.correction_ctx,
                    trie_match.slot,
                    trie_match.canonical_value,
                    trie_match.confidence,
                    span,
                    trie_match.alias_text,
                    self.operation_log,
                )
                self.cursor += consumed
                continue

            # 8. Check standalone budget shorthand like "2k", "1.5k" when not preceded by "under"
            if tok.endswith("k") and tok[:-1].replace(".", "").isdigit():
                val = parse_number_tokens([tok])
                if val is not None and val >= 100:
                    bgt = BudgetConstraint(
                        maximum=val,
                        include_maximum=self.default_include_maximum,
                        source_text=tok,
                    )
                    span = (self.cursor, self.cursor)
                    apply_typed_slot_update(
                        self.slot_state,
                        self.correction_ctx,
                        "budget",
                        bgt,
                        0.85,
                        span,
                        tok,
                        self.operation_log,
                    )
                    self.cursor += 1
                    continue

            # 9. Check standalone numeric size during CORRECTION_PENDING ("size eight actually six slides", "size 8, I mean 7")
            if self.correction_ctx.state == "CORRECTION_PENDING" and _is_number_constituent(tok):
                val = parse_number_tokens([tok])
                if val is not None and (6 <= val <= 11 or val in (28, 30, 32, 34, 36)):
                    sz_str = str(int(val))
                    span = (self.cursor, self.cursor)
                    apply_typed_slot_update(
                        self.slot_state,
                        self.correction_ctx,
                        "size",
                        sz_str,
                        1.0,
                        span,
                        tok,
                        self.operation_log,
                    )
                    self.cursor += 1
                    continue

            # 10. Tri-gram fuzzy fallback (FR-03): try 2-token then 1-token window if not a stopword
            if tok not in STOPWORDS:
                if len(remaining) == 1 and not is_end_of_stream:
                    fuzzy_1 = self.alias_index.resolve_fuzzy_trigram(tok)
                    if fuzzy_1 is not None:
                        span = (self.cursor, self.cursor)
                        apply_typed_slot_update(
                            self.slot_state,
                            self.correction_ctx,
                            fuzzy_1.slot,
                            fuzzy_1.canonical_value,
                            fuzzy_1.confidence,
                            span,
                            tok,
                            self.operation_log,
                        )
                        self.cursor += 1
                        continue

                if len(remaining) >= 2:
                    two_word = f"{remaining[0]} {remaining[1]}"
                    fuzzy_2 = self.alias_index.resolve_fuzzy_trigram(two_word)
                    if fuzzy_2 is not None and len(fuzzy_2.canonical_value.split()) >= 2:
                        span = (self.cursor, self.cursor + 1)
                        apply_typed_slot_update(
                            self.slot_state,
                            self.correction_ctx,
                            fuzzy_2.slot,
                            fuzzy_2.canonical_value,
                            fuzzy_2.confidence,
                            span,
                            two_word,
                            self.operation_log,
                        )
                        self.cursor += 2
                        continue

                fuzzy_1 = self.alias_index.resolve_fuzzy_trigram(tok)
                if fuzzy_1 is not None:
                    span = (self.cursor, self.cursor)
                    apply_typed_slot_update(
                        self.slot_state,
                        self.correction_ctx,
                        fuzzy_1.slot,
                        fuzzy_1.canonical_value,
                        fuzzy_1.confidence,
                        span,
                        tok,
                        self.operation_log,
                    )
                    self.cursor += 1
                    continue

            # 11. Unmatched token or stopword: advance safely without clearing CORRECTION_PENDING!
            if tok not in STOPWORDS:
                self.unmatched_spans.append((self.cursor, tok))
            self.cursor += 1

    def _try_parse_budget(self, remaining: list[str], is_end_of_stream: bool) -> str:
        """Attempt to parse a multi-token budget expression starting at `remaining[0]`."""
        first = remaining[0]

        # "between X and Y"
        if first == "between":
            if "and" not in remaining[1:6]:
                return "WAIT" if not is_end_of_stream and len(remaining) < 6 else "NO_MATCH"
            and_idx = remaining.index("and", 1)
            min_toks = remaining[1:and_idx]
            min_val = parse_number_tokens(min_toks)
            if min_val is None:
                return "NO_MATCH"

            max_toks: list[str] = []
            idx = and_idx + 1
            while idx < len(remaining) and _is_number_constituent(remaining[idx]):
                max_toks.append(remaining[idx])
                idx += 1

            if not max_toks:
                return "WAIT" if not is_end_of_stream else "NO_MATCH"
            if not is_end_of_stream and idx == len(remaining):
                last_tok = max_toks[-1]
                if (
                    last_tok in NUMBER_WORDS
                    or last_tok in MULTIPLIER_WORDS
                    or last_tok in HINDI_HALF_PREFIXES
                ):
                    return "WAIT"

            max_val = parse_number_tokens(max_toks)
            if max_val is None:
                return "NO_MATCH"

            consumed = idx
            src_text = " ".join(remaining[:consumed])
            bgt = BudgetConstraint(
                minimum=min_val,
                maximum=max_val,
                include_minimum=True,
                include_maximum=True,
                source_text=src_text,
            )
            span = (self.cursor, self.cursor + consumed - 1)
            apply_typed_slot_update(
                self.slot_state,
                self.correction_ctx,
                "budget",
                bgt,
                1.0,
                span,
                src_text,
                self.operation_log,
            )
            self.cursor += consumed
            return "CONSUMED"

        # "around X" / "about X"
        if first in ("around", "about", "approx"):
            num_toks, consumed, should_wait = self._collect_following_number(
                remaining, 1, is_end_of_stream
            )
            if should_wait:
                return "WAIT"
            if not num_toks:
                return "NO_MATCH"
            val = parse_number_tokens(num_toks)
            if val is None:
                return "NO_MATCH"
            delta = val * self.around_tolerance_ratio
            src_text = " ".join(remaining[:consumed])
            bgt = BudgetConstraint(
                minimum=round(val - delta, 2),
                maximum=round(val + delta, 2),
                include_minimum=True,
                include_maximum=True,
                source_text=src_text,
            )
            span = (self.cursor, self.cursor + consumed - 1)
            apply_typed_slot_update(
                self.slot_state,
                self.correction_ctx,
                "budget",
                bgt,
                0.95,
                span,
                src_text,
                self.operation_log,
            )
            self.cursor += consumed
            return "CONSUMED"

        # Upper-bound prefixes ("not more than", "under", "for under", "less than", "below", "within", "up to", "max", "budget")
        for p_toks in UPPER_BUDGET_PREFIXES:
            if (
                not is_end_of_stream
                and len(remaining) < len(p_toks)
                and p_toks[: len(remaining)] == tuple(remaining)
            ):
                # Do NOT stall on single preposition "for" ("for my brother", "for office");
                # only wait on prefixes like "not", "not more", "less", "up".
                if remaining[0] == "for":
                    continue
                return "WAIT"
            if tuple(remaining[: len(p_toks)]) == p_toks:
                num_toks, consumed, should_wait = self._collect_following_number(
                    remaining, len(p_toks), is_end_of_stream
                )
                if should_wait:
                    return "WAIT"
                if not num_toks:
                    return "NO_MATCH"
                val = parse_number_tokens(num_toks)
                if val is None:
                    return "NO_MATCH"
                src_text = " ".join(remaining[:consumed])
                bgt = BudgetConstraint(
                    maximum=val,
                    include_maximum=self.default_include_maximum,
                    source_text=src_text,
                )
                span = (self.cursor, self.cursor + consumed - 1)
                apply_typed_slot_update(
                    self.slot_state,
                    self.correction_ctx,
                    "budget",
                    bgt,
                    1.0,
                    span,
                    src_text,
                    self.operation_log,
                )
                self.cursor += consumed
                return "CONSUMED"

        # Lower-bound prefixes ("above", "over", "more than", "at least")
        for p_toks in LOWER_BUDGET_PREFIXES:
            if (
                not is_end_of_stream
                and len(remaining) < len(p_toks)
                and p_toks[: len(remaining)] == tuple(remaining)
            ):
                return "WAIT"
            if tuple(remaining[: len(p_toks)]) == p_toks:
                num_toks, consumed, should_wait = self._collect_following_number(
                    remaining, len(p_toks), is_end_of_stream
                )
                if should_wait:
                    return "WAIT"
                if not num_toks:
                    return "NO_MATCH"
                val = parse_number_tokens(num_toks)
                if val is None:
                    return "NO_MATCH"
                src_text = " ".join(remaining[:consumed])
                inc_min = True if p_toks in (("at", "least"), ("min",), ("minimum",)) else False
                bgt = BudgetConstraint(
                    minimum=val,
                    include_minimum=inc_min,
                    source_text=src_text,
                )
                span = (self.cursor, self.cursor + consumed - 1)
                apply_typed_slot_update(
                    self.slot_state,
                    self.correction_ctx,
                    "budget",
                    bgt,
                    1.0,
                    span,
                    src_text,
                    self.operation_log,
                )
                self.cursor += consumed
                return "CONSUMED"

        return "NO_MATCH"

    def _try_parse_hindi_postposition_budget(
        self, remaining: list[str], is_end_of_stream: bool
    ) -> str:
        """Parse Hindi postpositional budgets: '<number> tak', '<number> se kam', '<number> ke andar'."""
        if not _is_number_constituent(remaining[0]):
            return "NO_MATCH"

        num_toks: list[str] = []
        idx = 0
        while idx < len(remaining) and _is_number_constituent(remaining[idx]):
            num_toks.append(remaining[idx])
            idx += 1

        if not num_toks:
            return "NO_MATCH"

        after_num = remaining[idx:]
        if not after_num:
            if not is_end_of_stream:
                val_so_far = parse_number_tokens(num_toks)
                # Wait if number words or multi-digit price (e.g. 2000, 1700, saadhe teen hazaar) might be followed by "tak" / "se kam"
                if (
                    num_toks[-1] in NUMBER_WORDS
                    or num_toks[-1] in MULTIPLIER_WORDS
                    or num_toks[-1] in HINDI_HALF_PREFIXES
                    or (val_so_far is not None and val_so_far >= 100)
                ):
                    return "WAIT"
            return "NO_MATCH"

        for post_toks in HINDI_BUDGET_POSTPOSITIONS:
            if (
                not is_end_of_stream
                and len(after_num) < len(post_toks)
                and post_toks[: len(after_num)] == tuple(after_num)
            ):
                return "WAIT"
            if tuple(after_num[: len(post_toks)]) == post_toks:
                val = parse_number_tokens(num_toks)
                if val is None or val < 100:
                    return "NO_MATCH"
                consumed = idx + len(post_toks)
                src_text = " ".join(remaining[:consumed])
                bgt = BudgetConstraint(
                    maximum=val,
                    include_maximum=self.default_include_maximum,
                    source_text=src_text,
                )
                span = (self.cursor, self.cursor + consumed - 1)
                apply_typed_slot_update(
                    self.slot_state,
                    self.correction_ctx,
                    "budget",
                    bgt,
                    1.0,
                    span,
                    src_text,
                    self.operation_log,
                )
                self.cursor += consumed
                return "CONSUMED"

        return "NO_MATCH"

    def _collect_following_number(
        self,
        remaining: list[str],
        start_offset: int,
        is_end_of_stream: bool,
    ) -> tuple[list[str], int, bool]:
        if len(remaining) <= start_offset:
            return [], start_offset, not is_end_of_stream

        num_toks: list[str] = []
        idx = start_offset
        while idx < len(remaining) and _is_number_constituent(remaining[idx]):
            # Stop if a multiplier ("hundred", "sau", "k") was already parsed and the next token is a small unit (e.g. "one more thing")
            if (
                num_toks
                and num_toks[-1] in ("hundred", "sau", "k")
                and remaining[idx] in NUMBER_WORDS
            ):
                break
            if (
                num_toks
                and num_toks[-1] in ("thousand", "hazaar", "hazar")
                and remaining[idx] == "one"
                and idx + 1 < len(remaining)
                and remaining[idx + 1] == "more"
            ):
                break
            num_toks.append(remaining[idx])
            idx += 1
            # Once "hundred" or "sau" or a "k" shorthand is reached, the price number is complete!
            if num_toks[-1] in ("hundred", "sau") or num_toks[-1].endswith("k"):
                break

        if not num_toks:
            return [], start_offset, False

        # Wait if compound number words could still continue (e.g., "one thousand" -> "one thousand five hundred")
        if not is_end_of_stream and idx == len(remaining):
            last_tok = num_toks[-1]
            # Once "hundred" or "sau" or a "k" shorthand is reached, the price number is complete!
            if last_tok in ("hundred", "sau") or last_tok.endswith("k"):
                return num_toks, idx, False
            if (
                last_tok in NUMBER_WORDS
                or last_tok in MULTIPLIER_WORDS
                or last_tok in HINDI_HALF_PREFIXES
                or last_tok.rstrip(".") in CURRENCY_WORDS
            ):
                return num_toks, idx, True

        return num_toks, idx, False

    def _try_parse_explicit_size(self, remaining: list[str], is_end_of_stream: bool) -> str:
        """Parse 'size nine', 'size 10', 'size 9 UK', 'UK 9', 'waist 32', '32 waist', 'das number'."""
        first = remaining[0]

        # Pattern A: "size <X> [uk]", "uk <X>", "waist <X>"
        if first in ("size", "uk", "waist"):
            if len(remaining) == 1:
                return "WAIT" if not is_end_of_stream else "NO_MATCH"

            # Wait if remaining tokens could form a 3-token size like "size extra small" or "size double xl"
            if not is_end_of_stream and len(remaining) == 2 and remaining[1] in ("extra", "double"):
                return "WAIT"

            # Try longest trie match in size slot starting at 0 or 1
            m0 = self.alias_index.match_longest_trie_prefix(
                remaining, start_idx=0, allowed_slots=("size",)
            )
            if m0 is not None:
                consumed = m0.token_length
                if consumed < len(remaining) and remaining[consumed] == "uk":
                    consumed += 1
                span = (self.cursor, self.cursor + consumed - 1)
                apply_typed_slot_update(
                    self.slot_state,
                    self.correction_ctx,
                    "size",
                    m0.canonical_value,
                    1.0,
                    span,
                    " ".join(remaining[:consumed]),
                    self.operation_log,
                )
                self.cursor += consumed
                return "CONSUMED"

            m1 = self.alias_index.match_longest_trie_prefix(
                remaining, start_idx=1, allowed_slots=("size",)
            )
            if m1 is not None:
                consumed = 1 + m1.token_length
                if consumed < len(remaining) and remaining[consumed] == "uk":
                    consumed += 1
                span = (self.cursor, self.cursor + consumed - 1)
                apply_typed_slot_update(
                    self.slot_state,
                    self.correction_ctx,
                    "size",
                    m1.canonical_value,
                    1.0,
                    span,
                    " ".join(remaining[:consumed]),
                    self.operation_log,
                )
                self.cursor += consumed
                return "CONSUMED"

            # Numeric size ("size nine", "uk 10", "waist 34")
            val = parse_number_tokens([remaining[1]])
            if val is not None and 1 <= val <= 50:
                sz_str = str(int(val)) if val == int(val) else str(val)
                consumed = 2
                if len(remaining) > 2 and remaining[2] == "uk":
                    consumed = 3
                span = (self.cursor, self.cursor + consumed - 1)
                apply_typed_slot_update(
                    self.slot_state,
                    self.correction_ctx,
                    "size",
                    sz_str,
                    1.0,
                    span,
                    " ".join(remaining[:consumed]),
                    self.operation_log,
                )
                self.cursor += consumed
                return "CONSUMED"

        # Pattern B: "<number> waist", "<number> uk", "<number> number" ("32 waist", "9 uk", "das number")
        if _is_number_constituent(first):
            val = parse_number_tokens([first])
            if val is not None and 1 <= val <= 50:
                if len(remaining) == 1 and not is_end_of_stream:
                    return "WAIT"
                if (
                    len(remaining) >= 2
                    and remaining[1] in ("waist", "uk", "number", "size")
                    and not (first == "one" and remaining[1] == "size")
                ):
                    sz_str = str(int(val)) if val == int(val) else str(val)
                    span = (self.cursor, self.cursor + 1)
                    apply_typed_slot_update(
                        self.slot_state,
                        self.correction_ctx,
                        "size",
                        sz_str,
                        1.0,
                        span,
                        f"{first} {remaining[1]}",
                        self.operation_log,
                    )
                    self.cursor += 2
                    return "CONSUMED"

        return "NO_MATCH"
