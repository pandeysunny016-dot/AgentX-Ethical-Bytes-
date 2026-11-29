"""Token and phrase normalization utilities (FR-03)."""
from __future__ import annotations

import re
import unicodedata

NUMBER_WORDS: dict[str, float] = {
    "zero": 0,
    "one": 1,
    "ek": 1,
    "two": 2,
    "do": 2,
    "three": 3,
    "teen": 3,
    "four": 4,
    "chaar": 4,
    "char": 4,
    "five": 5,
    "paanch": 5,
    "panch": 5,
    "six": 6,
    "chhah": 6,
    "cheh": 6,
    "seven": 7,
    "saat": 7,
    "eight": 8,
    "aath": 8,
    "nine": 9,
    "nau": 9,
    "ten": 10,
    "das": 10,
    "eleven": 11,
    "gyarah": 11,
    "twelve": 12,
    "barah": 12,
    "thirteen": 13,
    "terah": 13,
    "fourteen": 14,
    "chaudah": 14,
    "fifteen": 15,
    "pandrah": 15,
    "sixteen": 16,
    "solah": 16,
    "seventeen": 17,
    "satrah": 17,
    "eighteen": 18,
    "atharah": 18,
    "nineteen": 19,
    "unnis": 19,
    "twenty": 20,
    "bees": 20,
    "twenty-five": 25,
    "pachis": 25,
    "thirty": 30,
    "tees": 30,
    "forty": 40,
    "chalis": 40,
    "fifty": 50,
    "pachas": 50,
    "sixty": 60,
    "saath": 60,
    "seventy": 70,
    "sattar": 70,
    "eighty": 80,
    "assi": 80,
    "ninety": 90,
    "nabbe": 90,
    # Hindi fractional multipliers
    "dedh": 1.5,
    "dhai": 2.5,
    "dhaai": 2.5,
}

HINDI_HALF_PREFIXES: set[str] = {"saadhe", "sadhe", "saade"}

MULTIPLIER_WORDS: dict[str, float] = {
    "hundred": 100.0,
    "sau": 100.0,
    "thousand": 1000.0,
    "k": 1000.0,
    "hazar": 1000.0,
    "hazaar": 1000.0,
}

CURRENCY_WORDS: set[str] = {"rs", "rs.", "inr", "rupees", "rupee", "₹", "$"}

_PUNCT_EDGE_RE = re.compile(r"^[^\w₹$&'-]+|[^\w&'-]+$")
_MULTI_SPACE_RE = re.compile(r"\s+")
_SHORTHAND_NUM_RE = re.compile(
    r"^(?:rs\.?|inr|₹|\$)?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(k|thousand|hazaar|hazar|sau|hundred)?$",
    re.IGNORECASE,
)


def normalize_token(raw_token: str) -> str:
    """Normalize a single token while preserving meaningful alphanumeric characters and decimals."""
    if not raw_token:
        return ""
    text = unicodedata.normalize("NFKC", raw_token).lower().strip()
    text = text.replace("—", " ").replace("–", " ")
    text = _PUNCT_EDGE_RE.sub("", text)
    # Strip leading currency symbols attached to digits ("₹1,500" -> "1,500", "₹1500" -> "1500")
    if text.startswith("₹") and len(text) > 1:
        text = text[1:].strip()
    elif text.startswith("$") and len(text) > 1:
        text = text[1:].strip()
    elif text.startswith("rs.") and len(text) > 3:
        text = text[3:].strip()
    # Strip trailing period/comma
    text = text.rstrip(".,;:!?")
    text = _MULTI_SPACE_RE.sub(" ", text).strip()
    return text


def normalize_phrase(raw_phrase: str) -> str:
    """Normalize a multi-token phrase into space-separated normalized tokens."""
    if not raw_phrase:
        return ""
    raw_parts = raw_phrase.replace("—", " ").replace("–", " ").replace(",", " ").split()
    tokens = [normalize_token(p) for p in raw_parts]
    return " ".join(t for t in tokens if t)


def parse_number_tokens(tokens: list[str]) -> float | None:
    """Parse a sequence of 1..6 normalized tokens into a numeric value (English + Hindi).

    Examples:
        ["2000"] -> 2000.0
        ["0.8k"] -> 800.0
        ["1.1k"] -> 1100.0
        ["3.7k"] -> 3700.0
        ["two", "thousand"] -> 2000.0
        ["one", "thousand", "five", "hundred"] -> 1500.0
        ["two", "thousand", "five", "hundred"] -> 2500.0
        ["forty", "five", "hundred"] -> 4500.0
        ["thirty", "seven", "hundred"] -> 3700.0
        ["saadhe", "teen", "hazaar"] -> 3500.0
        ["dhai", "hazaar"] -> 2500.0
        ["pandrah", "sau"] -> 1500.0
        ["satrah", "sau"] -> 1700.0
        ["das"] -> 10.0
    """
    if not tokens:
        return None
    cleaned_toks = [
        t.replace(",", "").lstrip("₹$").rstrip(".,;:!?").strip()
        for t in tokens
        if t and t.lower().rstrip(".") not in CURRENCY_WORDS and t != "and"
    ]
    cleaned_toks = [t for t in cleaned_toks if t]
    if not cleaned_toks:
        return None

    joined = " ".join(cleaned_toks)
    m_short = _SHORTHAND_NUM_RE.match(joined)
    if m_short:
        val = float(m_short.group(1).replace(",", ""))
        unit = (m_short.group(2) or "").lower()
        if unit in ("k", "thousand", "hazaar", "hazar"):
            val *= 1000.0
        elif unit in ("hundred", "sau"):
            val *= 100.0
        return val

    total = 0.0
    current = 0.0
    matched_any = False
    pending_half = False

    for tok in cleaned_toks:
        if tok in HINDI_HALF_PREFIXES:
            pending_half = True
            matched_any = True
            continue

        # Check if token is a raw float or int or shorthand like "1.5k"
        m_tok = _SHORTHAND_NUM_RE.match(tok)
        if m_tok:
            v = float(m_tok.group(1))
            if pending_half:
                v += 0.5
                pending_half = False
            u = (m_tok.group(2) or "").lower()
            if u in ("k", "thousand", "hazaar", "hazar"):
                v *= 1000.0
                total += v
            elif u in ("hundred", "sau"):
                v *= 100.0
                current += v
            else:
                current += v
            matched_any = True
            continue

        if tok in NUMBER_WORDS:
            v = float(NUMBER_WORDS[tok])
            if pending_half:
                v += 0.5
                pending_half = False
            current += v
            matched_any = True
        elif tok in MULTIPLIER_WORDS:
            mult = float(MULTIPLIER_WORDS[tok])
            if current == 0.0:
                current = 1.0
            current *= mult
            if mult >= 1000.0:
                total += current
                current = 0.0
            matched_any = True
        else:
            return None

    if not matched_any or pending_half:
        return None
    return total + current


def generate_char_trigrams(text: str, pad: str = "$$") -> set[str]:
    """Generate boundary-padded character tri-grams for approximate alias lookup (FR-02, FR-03)."""
    norm = normalize_phrase(text)
    if not norm:
        return set()
    padded = f"{pad}{norm}{pad}"
    if len(padded) < 3:
        return {padded}
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def compute_trigram_similarity(grams_a: set[str], grams_b: set[str], metric: str = "dice") -> float:
    """Compute Dice or Jaccard similarity between two character tri-gram sets."""
    if not grams_a or not grams_b:
        return 0.0
    intersection = len(grams_a & grams_b)
    if intersection == 0:
        return 0.0
    if metric == "jaccard":
        union = len(grams_a | grams_b)
        return intersection / union if union > 0 else 0.0
    return (2.0 * intersection) / (len(grams_a) + len(grams_b))
