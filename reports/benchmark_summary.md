# ST-BIC Benchmark & Validation Summary Report

**Date**: 30 November 2026  
**Dataset Mode**: `[SYNTHETIC FIXTURE — NOT OFFICIAL BENCHMARK]` (`tests/fixtures/synthetic_catalogue.csv` — 62 products; `tests/fixtures/synthetic_dev.jsonl` — 40 streaming requests, 423 token events)  
**Runtime**: Python 3.12.16 on macOS ARM64

> [!IMPORTANT]
> **Missing-Input Policy Notice (PRD Section 0 & Section 17)**:
> Because the official starter-kit files (`catalogue.csv`, `dev.jsonl`, `search.py`, `evaluate.py`) were not present in the workspace, all numbers below were measured on the deterministic synthetic fixture suite in `tests/fixtures/`. When the official starter-kit files are placed in the repository root (or `data/`), re-running `scripts/run_benchmark.py` and `scripts/tune_threshold.py` will automatically execute against the official files.

---

## 1. Baseline vs. ST-BIC Comparison (Synthetic Development Fixture)

| Metric | Wait-Until-End Baseline | ST-BIC ($\tau = 0.12$ Default) | ST-BIC ($\tau = 0.15$ CV-Tuned) |
| :--- | :---: | :---: | :---: |
| **Accuracy** | **100.00%** (40/40) | **100.00%** (40/40) | **100.00%** (40/40) |
| **Wrong Commits** | **0** | **0** | **0** |
| **Early Commits** | 0 / 40 | 32 / 40 (80.0%) | 37 / 40 (92.5%) |
| **Mean Commit Token Index (0-based)** | 9.575 | 7.450 | 5.625 |
| **Mean Words Saved (Earliness)** | 0.000 words | **2.125 words** | **3.950 words** |
| **Mean Earliness Fraction** | 0.00% | **21.12%** | **38.76%** |
| **Mean Searches / Request** | 1.00 | 4.95 | 4.95 |
| **Mean Wasted Searches / Request** | 0.00 | 1.15 | 1.15 |
| **Duplicate Searches Avoided** | 0 | 215 | 215 |
| **Mid-Request Correction Success Rate** | 100.0% (5/5) | **100.0%** (5/5) | **100.0%** (5/5) |
| **Late-Constraint Success Rate** | 100.0% (33/33) | **100.0%** (33/33) | **100.0%** (33/33) |
| **p50 Per-Token Latency (warm)** | 0.0145 ms | **0.0237 ms** | **0.0237 ms** |
| **p95 Per-Token Latency (warm)** | 0.0453 ms | **0.0466 ms** | **0.0466 ms** |

---

## 2. 5-Fold Query-Level Cross-Validation & Threshold Sweep

Prefixes were split strictly by `request_id` across 5 folds (`scripts/tune_threshold.py`) so that prefixes from the same request never crossed training and validation folds.

- **Mean 5-Fold Cross-Validated Brier Score**: `0.09308` (across 423 held-out prefix states)
- **Safety Gate Criterion**: `mean_accuracy >= mean_baseline_accuracy` AND `total_wrong_commits == 0`

| Threshold $\tau$ | Held-Out Accuracy | Baseline Accuracy | Total Wrong Commits | Mean Words Saved | Mean Earliness % | Safety Gate |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `0.03` | 100.00% | 100.00% | 0 | 1.850 | 18.12% | **PASS** |
| `0.05` | 100.00% | 100.00% | 0 | 1.850 | 18.12% | **PASS** |
| `0.08` | 100.00% | 100.00% | 0 | 2.125 | 21.13% | **PASS** |
| `0.10` | 100.00% | 100.00% | 0 | 2.550 | 25.15% | **PASS** |
| `0.12` | 100.00% | 100.00% | 0 | 3.100 | 30.36% | **PASS** |
| `0.15` | 100.00% | 100.00% | 0 | **3.950** | **38.76%** | **PASS (Optimal)** |
| `0.18` | 97.50% | 100.00% | 1 | 4.800 | 47.45% | REJECT |
| `0.20` | 97.50% | 100.00% | 1 | 5.300 | 52.09% | REJECT |
| `0.25` | 97.50% | 100.00% | 1 | 5.975 | 58.83% | REJECT |
| `0.30` | 97.50% | 100.00% | 1 | 6.075 | 59.88% | REJECT |
| `0.40` | 92.50% | 100.00% | 3 | 6.075 | 59.99% | REJECT |

---

## 3. Per-Stage Latency Profile (`scripts/profile_latency.py`)

Measured on macOS ARM64 with Python 3.12.16:
- **Cold Catalogue & Tri-Gram Index Startup**: `2.831 ms` (built once at process startup)
- **Warm Per-Token Breakdown**:
  - `parse_ms` (normalization, phrase trie, tri-gram fallback, lookahead buffer, correction state machine): `p50 = 0.0094 ms`, `p95 = 0.0352 ms`
  - `candidates_ms` (inverted index set intersections & price predicate): `p50 = 0.0020 ms`, `p95 = 0.0030 ms`
  - `search_ms` (speculative prefetch & versioned LRU cache lookup): `p50 = 0.0020 ms`, `p95 = 0.0075 ms`
  - `risk_gate_ms` (Bayesian future-slot hazard + commitment gate verification): `p50 = 0.0072 ms`, `p95 = 0.0150 ms`
  - **Total Per-Token Latency**: `p50 = 0.0237 ms`, `p95 = 0.0466 ms`
