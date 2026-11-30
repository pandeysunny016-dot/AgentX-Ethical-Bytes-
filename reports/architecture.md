# ST-BIC System Architecture & Competition Abstract

**Competition**: Techfest 2026-27 — AgentX: The Agentic Commerce Challenge  
**Track**: Challenge 1 — Anticipatory Commerce  
**System**: ST-BIC (*Speculative Tri-Gram Trie with Bayesian Intent Commitment*)

---

## 1. Competition Abstract (<= 500 Words)

Conventional e-commerce search systems wait for a shopper to finish typing an entire query before resolving product filters or retrieving results. In streaming conversational commerce—where requests arrive one word at a time and frequently contain mid-sentence self-corrections (*"black running shoes — no wait, white running shoes"*) or late budget constraints (*"under two thousand"*)—a naive early-commit heuristic suffers catastrophic wrong-commit penalties, while a wait-until-end baseline sacrifices anticipatory latency.

We present **ST-BIC (Speculative Tri-Gram Trie with Bayesian Intent Commitment)**, a local-first, sub-millisecond streaming product-selection architecture that strictly decouples **intent extraction**, **speculative candidate prefetching**, and **irreversible SKU commitment**.

First, incoming tokens pass through a deterministic **Token Normalizer**, **Slot-Scoped Phrase Tries**, and a **Character Tri-Gram Alias Resolver** (`src/st_bic/alias_index.py`). Exact multi-token aliases and Hindi-English code-mixed terms (*"kala"*, *"safed"*, *"daudne wale jootey"*) resolve in $O(L)$ trie transitions. When exact lookup fails, slot-scoped character tri-gram postings retrieve fuzzy candidates scored by Dice similarity, accepting a match only when both a minimum similarity floor and a strict top-two runner-up margin are satisfied. A lookahead phrase buffer (`src/st_bic/parser.py`) prevents premature emission on partial numeric phrases (*"under"*, *"two"* $\rightarrow$ *"two thousand"*, *"between 2000 and 2600"*).

Second, a **Scope-Aware Correction State Machine** (`src/st_bic/corrections.py`) handles mid-request revisions (*"no wait"*, *"scratch that"*, *"actually make it"*, *"instead"*, *"not ..."*, *"forget the size"*). Rather than blindly popping the most recently updated slot, ST-BIC identifies the target slot from replacement provenance, applies a typed operation (`REPLACE`, `REMOVE`, `NEGATE`, `SET`), increments a monotonic `state_version`, and invalidates stale cache entries.

Third, the **Candidate Engine** (`src/st_bic/candidates.py`) intersects inverted categorical indexes (`category`, `colour`, `size`, `brand`) smallest-set-first and applies numeric budget predicates. When the candidate pool narrows to $\le 25$ SKUs, the **Speculative Prefetch Manager** (`src/st_bic/prefetch.py`) launches early local searches via `SearchAdapter`, suppressing duplicate constraint signatures in a versioned LRU cache and discarding any stale result whose `state_version` lags the active state.

Finally, the **Bayesian Intent Risk Estimator** (`src/st_bic/risk.py`) computes the posterior hazard that the current top-ranked SKU will be overturned by future words:
$$P(\text{winner changes} \mid \text{prefix}) = 1 - \prod_{k \in \text{unfilled}} (1 - q_k \cdot r_k)$$
where $q_k$ is the Beta-Binomial smoothed probability that unfilled slot $k$ will appear later given the observed category, and $r_k$ measures both candidate-pool disagreement and catalogue-level price/attribute vulnerability. Crucially, ST-BIC never equates a 1-SKU candidate pool with zero risk when unfilled slots remain vulnerable. A query-level cross-validated logistic calibration layer refines the hazard estimate without future-token leakage, and the **Commitment Gate** (`src/st_bic/commitment.py`) emits `COMMIT` only when $P(\text{winner changes}) \le \tau$ and all parser/correction safety checks pass.

---

## 2. Logical Architecture Diagram

```mermaid
flowchart TD
    CAT["catalogue.csv"] --> CIB["Catalogue Index Builder (catalogue.py / indexes.py)"]
    ALI["config/aliases.json"] --> AIB["Slot Phrase Tries & Tri-Gram Postings (alias_index.py)"]
    CIB --> AIB
    WS["Incoming Word Stream"] --> NORM["Token & Number Normalizer (normalization.py)"]
    NORM --> AIB
    AIB --> PARSER["Streaming Slot Parser & Lookahead Buffer (parser.py)"]
    PARSER --> CORR["Scope-Aware Correction Manager (corrections.py)"]
    CORR --> STATE["Versioned SlotState (constraints.py)"]
    STATE --> CAND["Smallest-First Candidate Engine (candidates.py)"]
    CAND --> PREF["Speculative Prefetch & Versioned LRU Cache (prefetch.py)"]
    PREF --> RANK["Search Adapter & Deterministic Ranker (search_adapter.py / ranking.py)"]
    CAND --> RISK["Bayesian Future-Slot Hazard & Calibration (risk.py)"]
    RANK --> RISK
    RISK --> GATE["Commitment Gate & Full Verification (commitment.py)"]
    GATE --> OUT["EngineDecision: WAIT | PREFETCH | COMMIT | FINALIZE"]
    OUT --> TEL["Structured JSONL Telemetry & Evaluator Adapter (telemetry.py / evaluator_adapter.py)"]
```

---

## 3. Component Summary

| Module | File | Responsibility |
| :--- | :--- | :--- |
| Data Models | [constraints.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/constraints.py) | `Product`, `BudgetConstraint`, `SlotState`, `StreamEvent`, `RiskEstimate`, `EngineDecision` |
| Catalogue Loader | [catalogue.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/catalogue.py) | Validates CSV schema, SKU uniqueness, numeric prices, and reports malformed rows |
| Inverted Indexes | [indexes.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/indexes.py) | In-memory slot inverted indexes (`category`, `colour`, `size`, `brand`) + direct-scan reference |
| Phrase Tries & Tri-Grams | [alias_index.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/alias_index.py) | Multi-token slot phrase tries + boundary-padded character tri-gram postings with top-two margin rule |
| Normalizer | [normalization.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/normalization.py) | Unicode NFKC, punctuation stripping, number-word & shorthand (`2k`, `two thousand`) parsing |
| Streaming Parser | [parser.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/parser.py) | Lookahead token buffer for multi-word budgets, explicit sizes, phrase tries, and fuzzy fallback |
| Correction Engine | [corrections.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/corrections.py) | Scope-aware `REPLACE`, `REMOVE`, `NEGATE`, `SET` operations without popping unrelated slots |
| Candidate Engine | [candidates.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/candidates.py) | Set intersections + numeric budget predicates + per-slot removal diagnostics |
| Search & Ranking | [search_adapter.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/search_adapter.py) / [ranking.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/ranking.py) | Auto-binds official `search.py` when present; deterministic tie-breaking and call accounting |
| Prefetch & Cache | [prefetch.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/prefetch.py) | Early search trigger ($\le 25$ candidates), signature deduplication, and stale `state_version` rejection |
| Risk Estimator | [risk.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/risk.py) | Beta-Binomial future-slot hazard $q_k$, candidate vulnerability $r_k$, and query-level logistic calibration |
| Commitment Gate | [commitment.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/commitment.py) | Irreversible `COMMIT` vs `WAIT` policy + end-of-stream full-constraint verification |
| Official Adapter | [agent.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/agent.py) | Official `evaluate.py` adapter (`start`, `observe`, `finish`) using counted `tools.search()` |
| Stream Orchestrator | [stream.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/stream.py) | Per-request isolation, stage timers, and token-by-token execution loop |
| Evaluator Adapter | [evaluator_adapter.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/src/st_bic/evaluator_adapter.py) | Resolves starter files, prevents prefix fold leakage, and runs Baseline vs ST-BIC |
