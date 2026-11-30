# Correction & Code-Mixed Safety Report

**Target**: Zero wrong commitments under mid-sentence corrections, late constraints, and Hindi-English code-mixed inputs.  
**Official Penalty Context**: In `evaluate.py`, every wrong commitment incurs `-1.0` per request even if subsequently corrected (`score = ... - 1.0 * wrong_commits`).

---

## 1. Official `dev.jsonl` Robustness Results

| Subset | Requests ($n$) | Final Accuracy | Wrong Commits | Earliness | Score |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `correction` | 55 | **1.000 (55/55)** | **0** | 9.1% | **45.4** |
| `late_constraint` | 50 | **1.000 (50/50)** | **0** | 9.9% | **46.0** |
| `code_mixed` | 25 | **1.000 (25/25)** | **0** | 7.1% | **44.3** |

---

## 2. Mechanisms Protecting Against Wrong Commitments

1. **Scope-Aware Correction State Machine (`src/st_bic/corrections.py`, `src/st_bic/parser.py`)**:
   - Supports English and Hindi-English correction markers: `oops`, `sorry`, `i mean`, `i meant`, `wait i meant`, `sorry i meant`, `no change that to`, `no no`, `or rather`, `actually make`, `scratch that`, `nahi`, `matlab`.
   - Applies typed operations (`REPLACE`, `REMOVE`, `NEGATE`, `SET`) only to the targeted slot while preserving all other active constraints (`category`, `colour`, `size`, `budget`, `brand`).
   - Increments `state_version` on every change so stale prefetch entries cannot overwrite the updated state.

2. **Mid-Sentence Correction Hazard Floor (`src/st_bic/risk.py`)**:
   - Even when all 5 slots are populated and `candidate_count == 1`, a speaker mid-sentence may still append `"sorry, I meant XL"` or `"no, change that to large"` (observed in 19/55 correction requests in `dev.jsonl` where all slots appeared complete before the correction marker).
   - `BayesianIntentRiskEstimator.estimate_risk()` enforces `mid_sentence_correction_floor = 0.15` (above $\tau = 0.08$) unless one of three verified safe discourse conditions holds:
     1. **Closing discourse trigger** (`is_closing_discourse_trigger`): terminal politeness/occasion tail (`please`, `thanks`, `thank`, `nothing`, `chahiye`, `milega`, `dikhao`, `hai`, `if`, `as`, `need`, `for my/a/the/office`) after $\ge 5$ tokens.
     2. **Post-correction 5-slot completion**: a `REPLACE`/`REMOVE`/`NEGATE` or post-marker `SET` has already resolved, all 5 slots (`category`, `colour`, `size`/`sizeless`, `brand`, `budget`) are filled, and no phrase buffer or trailing punctuation is pending.
     3. **Post-late-constraint completion**: a late-constraint cue (`also`, `oh`, `aur`, `one more`, mid-sentence `and`) has been followed by a resolved slot update.

3. **Hindi-English Code-Mixed & Numeric Normalization (`src/st_bic/normalization.py`, `src/st_bic/parser.py`)**:
   - Handles Hindi colour/category aliases (`kala`, `safed`, `neela`, `bhura`, etc.), Hindi budget postpositions (`tak`, `se kam`, `ke andar`), Hindi fraction/compound numbers (`saadhe teen hazaar` $\rightarrow 3500$, `dhai hazaar` $\rightarrow 2500$, `pandrah sau` $\rightarrow 1500$), and size patterns (`das number` $\rightarrow 10$, `M size`, `waist 32`, `one-size`).

4. **End-of-Stream Verification (`agent.py` & `src/st_bic/commitment.py`)**:
   - `Agent.finish()` flushes any pending multi-token buffer (`_consume_buffer(is_end_of_stream=True)`), checks if the final `constraint_signature()` was already searched via `tools.search()`, and re-queries once only if constraints changed after an early commit (or uses progressive relaxation only on 0-hit strict searches).
