# Official Rezolve Benchmark Summary

**Dataset**: `dev.jsonl` (300 streaming shopping requests, 1,074 products in `catalogue.csv`)  
**Evaluator**: `evaluate.py` (unmodified official scoring harness)  
**Agent**: `agent.py` (ST-BIC Official Competition Adapter, $\tau = 0.08$)

---

## 1. Headline Results (Official `evaluate.py`)

| Metric | Official Baseline | ST-BIC (`agent.py`) | Delta |
| :--- | :---: | :---: | :---: |
| **Composite SCORE** | **20.0** | **44.4** | **+24.4** |
| **Final Accuracy** | 0.527 (52.7%) | **1.000 (100.0%)** | +47.3 pp |
| **Wrong Commits** | 0 in 0 requests | **0 in 0 requests** | 0 |
| **Earliness** | 0.00 words (0.0%) | **1.07 words (7.3%)** | +7.3 pp |
| **Oracle Earliness Ceiling** | 16.3% | 16.3% | — |
| **Searches / Request** | 1.53 | **1.01** | -0.52 |
| **Wasted Searches / Request** | 0.53 | **0.01** | -0.52 |
| **Latency (mean / p95)** | 0.00 ms / 0.00 ms | **0.07 ms / 0.28 ms** | < 0.3 ms/word |

---

## 2. Per-Tag Breakdown

| Tag | Count ($n$) | Baseline Acc | ST-BIC Acc | ST-BIC Wrong Commits | ST-BIC Earliness | Baseline Score | ST-BIC Score |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `code_mixed` | 25 | 0.480 | **1.000** | 0 | 7.1% | 18.6 | **44.3** |
| `correction` | 55 | 0.473 | **1.000** | 0 | 9.1% | 17.8 | **45.4** |
| `late_constraint` | 50 | 0.440 | **1.000** | 0 | 9.9% | 16.7 | **46.0** |
| `plain` | 177 | 0.559 | **1.000** | 0 | 6.3% | 21.2 | **43.8** |

---

## 3. Slot Filter Accuracy (Reported at Last Word vs Gold Filters, 300 Requests)

| Slot | Accuracy |
| :--- | :---: |
| `category` | **1.00** |
| `colour` | **0.99** |
| `size` | **1.00** |
| `brand` | **1.00** |
| `max_price` | **0.99** |

*(Note: The 4 requests where `max_price` is still buffered in `observe()` at the last word flush cleanly in `finish()`, yielding 100% final SKU accuracy across all 300 requests.)*

---

## 4. Query-Level 5-Fold Cross-Validation ($\tau$ Threshold Sweep)

From `experiments/results/official_threshold_cv.json` (5-fold query-level CV without held-out fold leakage):

| $\tau$ | Full-Dev Accuracy | Wrong Commits | Early Share | Wasted Searches | Official SCORE |
| :---: | :---: | :---: | :---: | :---: | :---: |
| 0.01 | 1.000 | 0 | 4.77% | 0.000 | 42.86 |
| 0.02 | 1.000 | 0 | 6.70% | 0.000 | 44.02 |
| 0.05 | 1.000 | 0 | 6.99% | 0.000 | 44.19 |
| **0.08** | **1.000** | **0** | **7.29%** | **0.007** | **44.36** |
| 0.12 | 1.000 | 0 | 7.29% | 0.007 | 44.36 |
| 0.16 | 1.000 | 18 | 13.08% | 0.153 | 41.54 |
| 0.20 | 1.000 | 18 | 13.90% | 0.187 | 41.96 |
| 0.30 | 1.000 | 18 | 15.75% | 0.230 | 42.99 |

- **Selected $\tau$**: `0.08` across all 5 CV folds (held-out fold scores: 44.26, 45.68, 45.44, 42.60; 0 wrong commits in every fold).
- **Wasted searches**: Only 2 out of 300 requests (`dev-0002`, `dev-0291`) incurred 1 wasted search each (`0.01` mean).

---

## 5. Reproducible Commands

```bash
/opt/homebrew/bin/python3.12 evaluate.py
/opt/homebrew/bin/python3.12 evaluate.py --agent agent.py --log reports/official_results.jsonl
/opt/homebrew/bin/python3.12 -m unittest discover -s tests -p "test_*.py" -v
```
