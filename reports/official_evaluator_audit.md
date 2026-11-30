# Phase 1: Official Rezolve Evaluator & Starter-Kit Contract Audit

**Date**: 30 November 2026  
**Workspace**: `/Users/sunnypandey/My project (3)/Assets/agent_X`  
**Official Starter-Kit Files**: `catalogue.csv` (1,074 products), `dev.jsonl` (300 requests), `search.py`, `evaluate.py`, `README.md`

---

## 1. Official Contract Specifications (`evaluate.py`, `search.py`, `README.md`)

### 1.1 Agent Class Interface & Request Lifecycle
`evaluate.py` loads an agent class via `load_agent(spec)` (default class name `Agent` in `agent.py`) and executes a single instance across all requests:
```python
class Agent:
    def __init__(self, tools): ...
    def start(self, request_id): ...
    def observe(self, word): ...
    def finish(self): ...
```
- `__init__(self, tools)`: Receives a `Tools` instance exposing `tools.search(query="", filters=None, k=10)` and `tools.record_search(n=1)`.
- `start(self, request_id)`: Resets per-request state when a new request begins (`tools.searches` is reset to `0` by the harness right before `start()`).
- `observe(self, word)`: Called once per word in `req["words"]` (`t = 1 .. n`, 1-based word index).
  - Return `None` to wait.
  - Return a `dict` containing optional `"commit": product_id` (if `out.get("commit")` is non-empty and differs from `current`, the harness appends `(t, current)` to `commits`) and optional `"filters": {...}` (the harness records the last non-None `"filters"` dict as `reported` for `filter_accuracy()`).
- `finish(self)`: Called after all words in the request have been observed. Returns the final `product_id` (or `None` to keep the last committed `product_id`, since `final = agent.finish() or current`).

### 1.2 Search & Ranking Semantics (`search.py`)
- `FILTER_FIELDS = ("category", "colour", "size", "brand")`, plus numeric `max_price` and `min_price`.
- **Exact case-insensitive matching** on `category`, `colour`, `size`, and `brand`.
- **Inclusive price boundary**:
  - `if "max_price" in filters and p["price"] > filters["max_price"]: continue` (`price <= max_price`).
  - `if "min_price" in filters and p["price"] < filters["min_price"]: continue` (`price >= min_price`).
- **Keyword overlap + price tie-breaking**:
  - `q = set(tokens(query))` where `tokens(text) = re.findall(r"[a-z0-9]+", text.lower())`.
  - Each product's searchable token set is the union of tokens across `("title", "brand", "category", "colour", "size", "description")`.
  - Sorting key: `(-len(q & words), p["price"], p)` — highest keyword overlap with `query` first, then **lowest price**, then catalogue order.
- **Oracle Verification**: Running `search.search(req["text"], req["filters"], k=1)` across all 300 requests in `dev.jsonl` yields **300 / 300 (100.0%)** top-1 exact target match! This means whenever an agent extracts the exact gold filters and passes the accumulated query text to `tools.search(text, filters, k=1)`, the top-1 result is guaranteed to be the target product.

### 1.3 Official Scoring Formula (`evaluate.py:score_one`)
For each request of length $n$ words with ground-truth `target`:
- `correct = (final == target)`
- `wrong = sum(1 for _, c in commits if c != target)` (every commit to a non-target product counts as a wrong commit, even if revised later!)
- `first_right = next((t for t, c in commits if c == target), None)` (1-based word index $t \in \{1, \dots, n\}$)
- `early = (n - first_right) if (correct and not wrong and first_right) else 0`
- `wasted = max(0, searches - 1)`
- Per-request score:
  $$\text{score}_i = \begin{cases} 0.4 + 0.6 \times \frac{\text{early}}{n} & \text{if } \text{correct} \\ 0 & \text{otherwise} \end{cases} - 1.0 \times \text{wrong} - 0.02 \times \min(\text{wasted}, 10)$$
- Dataset `SCORE` is `100 * mean(score_i)`.
- **Official Baseline on `dev.jsonl` (300 requests)**:
  - `accuracy`: `0.527` (158 / 300)
  - `wrong commits`: `0`
  - `earliness`: `0.00` words (`0.0%`, oracle best possible `16.3%`)
  - `searches/request`: `1.53` (`wasted 0.53`)
  - `SCORE`: **`20.0`**

---

## 2. Comparison of Official Contract vs. Existing Synthetic Implementation (Root-Cause Analysis of Phase 3 Regressions)

Auditing our Milestone 1–8 synthetic implementation against the official 1,074-product `catalogue.csv` and 300-request `dev.jsonl` exposed **six concrete root causes** for the diagnostic gaps:

| Area | Synthetic Implementation Assumption | Official Rezolve Starter-Kit Contract | Root Cause of Regression & Required Fix |
| :--- | :--- | :--- | :--- |
| **1. Canonical Categories** | `config/aliases.json` mapped `"t shirt"` $\rightarrow$ `"t-shirt"` (singular), `"sweatshirt"` $\rightarrow$ `"hoodie"` (singular), `"formal shirt"` / `"casual shirt"` $\rightarrow$ separate categories | Official `catalogue.csv` has 16 plural categories: `backpacks, caps, dresses, headphones, hoodies, jackets, jeans, kurtas, running shoes, sandals, shirts, sneakers, t-shirts, track pants, wallets, watches` | **169/300 category mismatches!** Singulars (`shirt`, `kurta`, `dress`, `hoodie`, `t-shirt`, `jacket`, `cap`, `watch`, `wallet`, `backpack`, `sandal`, `sneaker`, `jean`) and synonyms (`slides`, `floaters` $\rightarrow$ `sandals`; `joggers`, `trackpants` $\rightarrow$ `track pants`; `runners`, `running sneakers`, `jogging shoes` $\rightarrow$ `running shoes`; `casual shoes`, `casual sneakers` $\rightarrow$ `sneakers`; `bag pack`, `rucksack` $\rightarrow$ `backpacks`; `headset` $\rightarrow$ `headphones`; `wrist watch`, `wristwatch` $\rightarrow$ `watches`; `hooded sweatshirt` $\rightarrow$ `hoodies`; `pair of jeans`, `denims` $\rightarrow$ `jeans`) must map to the exact 16 official plural category names. |
| **2. Canonical Colours** | `config/aliases.json` mapped `"navy"` & `"navy blue"` $\rightarrow$ `"blue"`, and `"olive"` & `"olive green"` $\rightarrow$ `"green"` | Official `catalogue.csv` treats `navy`, `blue`, `olive`, and `green` as distinct colours (`beige, black, blue, brown, gold, green, grey, maroon, navy, olive, pink, red, silver, tan, white, yellow`) | **46/300 colour mismatches!** `"navy"` and `"navy blue"` must map to `"navy"`; `"olive"` and `"olive green"` must map to `"olive"`; `"golden"` $\rightarrow$ `"gold"`; `"gray"` $\rightarrow$ `"grey"`; Hindi `"gulabi"` $\rightarrow$ `"pink"`, `"bhura"` / `"bhoora"` $\rightarrow$ `"brown"`, `"kaala"` $\rightarrow$ `"black"`, `"laal"` $\rightarrow$ `"red"`, `"safed"` $\rightarrow$ `"white"`, `"neela"` $\rightarrow$ `"blue"`, `"peela"` $\rightarrow$ `"yellow"`, `"hara"` $\rightarrow$ `"green"`. |
| **3. Canonical Sizes** | Only `6..11` and `s, m, l, xl, one-size` were configured; `"extra small"` matched `"small"` $\rightarrow$ `"S"`; `"double XL"` matched `"XL"` | Official `catalogue.csv` has 17 sizes: `6, 7, 8, 9, 10, 11`, waist sizes `28, 30, 32, 34, 36`, and apparel sizes `XS, S, M, L, XL, XXL` (and empty `""` for sizeless categories `backpacks, caps, headphones, wallets, watches`) | **18/300 size mismatches!** Must support `"extra small"` $\rightarrow$ `"XS"`, `"double xl"` / `"2xl"` / `"xxl"` $\rightarrow$ `"XXL"`, `"30 waist"` / `"waist 30"` $\rightarrow$ `"30"`, `"UK 9"` / `"9 UK"` $\rightarrow$ `"9"`, standalone size tokens (`XS`, `S`, `M`, `L`, `XL`, `XXL`, `small`, `medium`, `large`, `extra large`), and Hindi `"das number"` $\rightarrow$ `"10"`. |
| **4. Budget Expressions & Numbers** | Compound number words like `"one thousand five hundred"` split after `"one thousand"` because `total += current` flushed early; missing prefixes `"not more than"`, `"for under"`, `"budget"`, `"rs"`, `"₹"`, and Hindi postpositions (`"2000 tak"`, `"saadhe teen hazaar"`, `"dhai hazaar"`, `"pandrah sau se kam"`, `"satrah sau ke andar"`) | All budget filters in `dev.jsonl` map to `max_price` (inclusive `price <= max_price`), using prefix markers (`under`, `below`, `less than`, `not more than`, `within`, `max`, `up to`, `budget`, `for under`) or Hindi postpositions (`<amount> tak`, `<amount> se kam`, `<amount> ke andar`) and fractions (`saadhe teen hazaar` = 3500, `dhai hazaar` = 2500, `dedh hazaar` = 1500, `pandrah sau` = 1500, `satrah sau` = 1700) | **77/300 budget mismatches!** Fix compound number accumulation (`one thousand five hundred` = 1500, `twenty five hundred` = 2500, `thirty seven hundred` = 3700, `0.8k` = 800, `1.1k` = 1100, `3.7k` = 3700), support `not more than`, `budget`, `for under`, `rs.`/`₹`, and support Hindi numeric phrases and postpositions (`tak`, `se kam`, `ke andar`). |
| **5. Correction Markers** | Handled `no wait`, `scratch that`, `actually make it`, `instead`, `make that`, `not` | `dev.jsonl` uses additional markers: `"oops"`, `"sorry"`, `"I mean"`, `"I meant"`, `"wait, I meant"`, `"sorry, I meant"`, `"no, change that to"`, `"no no"`, `"or rather"`, `"actually"`, `"nahi"`, `"matlab"` | **Correction accuracy was 25.6%!** Expanding correction markers and handling prepositions inside replacements (`"make that in red"`, `"wait, I meant from Pacevo"`, `"change that to S size"`, `"make that waist 28"`) resolves all 55 correction requests. |
| **6. Search Accounting & Tie-Breaking** | `SearchAdapter` called `tools.search()` on every speculative prefetch ($\approx 4.95$ searches/request) and ranked ties by SKU ID | Every call to `tools.search()` beyond the first costs `-0.02` (`P_WASTE = 0.02`). Furthermore, `search.py` ranks ties by `(-keyword_overlap, price, catalogue_order)` | Calling `tools.search()` only when ready to commit (and at `finish()` only if not already committed to the current constraint state) keeps `searches/request` near `1.00` (`wasted = 0.00`), while matching `search.py`'s exact keyword + cheapest-price ranking! |
