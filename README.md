# ST-BIC: Speculative Tri-Gram Trie with Bayesian Intent Commitment

**Techfest 2026-27 — AgentX: The Agentic Commerce Challenge (Challenge 1: Anticipatory Commerce)**

ST-BIC is a local-first, streaming product-selection engine that receives shopping queries one word at a time, extracts constraints (`category`, `colour`, `size`, `budget`, `brand`) via slot-scoped phrase tries and character tri-gram postings, narrows a local product catalogue, launches version-safe speculative prefetches, and commits to a final SKU as early as safely possible using a calibrated Bayesian future-slot hazard estimator.

---

## 1. Key Capabilities

- **Streaming Slot & Multi-Word Phrase Parser (`src/st_bic/parser.py`)**: Buffers partial multi-token expressions (`under two thousand`, `between 2000 and 2600`, `size nine`, `running shoes`) so partial numbers never trigger premature budget filters.
- **Slot Phrase Tries & Conservative Tri-Gram Alias Resolver (`src/st_bic/alias_index.py`)**: Resolves exact multi-word aliases (including Hindi-English code-mixed terms such as `kala`, `safed`, `neela`, `laal`) in $O(L)$ trie transitions, and falls back to character tri-gram Dice similarity with a mandatory runner-up margin gate.
- **Scope-Aware Correction State Machine (`src/st_bic/corrections.py`)**: Handles mid-request self-corrections (`no wait`, `scratch that`, `actually make it`, `instead`, `make that`, `not ...`, `forget the size`) by applying typed operations (`REPLACE`, `REMOVE`, `NEGATE`, `SET`) to the intended slot while preserving all non-corrected constraints.
- **Versioned Speculative Prefetch Cache (`src/st_bic/prefetch.py`)**: Starts local search early when the candidate pool drops to $\le 25$ SKUs, deduplicates identical constraint signatures, and rejects stale results whose `state_version` lags behind a mid-request correction or late constraint.
- **Bayesian Future-Slot Hazard & Prefix-Only Calibration (`src/st_bic/risk.py`)**: Estimates $P(\text{current\_winner} \neq \text{final\_target\_sku} \mid \text{prefix})$ using Beta-Binomial smoothed future-slot appearance priors $q_k$ and candidate vulnerability $r_k$ (recognizing that even a 1-SKU pool remains vulnerable to unfilled slots).

---

## 2. Requirements & Setup

- **Python**: Python 3.11+ (`/opt/homebrew/bin/python3.12` on this machine)
- **External Dependencies**: Zero mandatory third-party packages (built entirely on the Python 3.12 standard library).

### Placing Official Starter-Kit Files
Drop the official Techfest AgentX starter-kit files into the repository root (or `data/`):
- `catalogue.csv` (root or `data/catalogue.csv`)
- `dev.jsonl` (root or `data/dev.jsonl`)
- `search.py` (root)
- `evaluate.py` (root)

> **Note**: When the official files are absent, ST-BIC automatically runs against the synthetic development fixtures in `tests/fixtures/` (`synthetic_catalogue.csv` and `synthetic_dev.jsonl`) and labels all outputs `[SYNTHETIC FIXTURE]`.

---

## 3. Exact Commands for Testing, Benchmarking & Live Demo

### A. Run Unit, Integration, Correction & Official Evaluator Tests (27 tests)
```bash
/opt/homebrew/bin/python3.12 -m unittest discover -s tests -p "test_*.py" -v
```

### A2. Run Official Rezolve Competition Evaluator (`evaluate.py`)
```bash
/opt/homebrew/bin/python3.12 evaluate.py
/opt/homebrew/bin/python3.12 evaluate.py --agent agent.py --log reports/official_results.jsonl
```

### B. Run Wait-Until-End Baseline
```bash
/opt/homebrew/bin/python3.12 scripts/run_baseline.py
```

### C. Run 5-Fold Query-Level Threshold Tuning & Risk Calibration
```bash
/opt/homebrew/bin/python3.12 scripts/tune_threshold.py
```

### D. Run Baseline vs. ST-BIC Benchmark & Export Token Traces
```bash
/opt/homebrew/bin/python3.12 scripts/run_benchmark.py
```
Outputs:
- `experiments/results/st_bic_run.json`
- `experiments/results/token_traces.jsonl`

### E. Profile Per-Stage and End-to-End Token Latency
```bash
/opt/homebrew/bin/python3.12 scripts/profile_latency.py
```
Output:
- `experiments/results/latency_profile.json`

### F. Run Live Token-by-Token CLI Streaming Demo
```bash
PYTHONPATH=src /opt/homebrew/bin/python3.12 -m st_bic.cli demo
```
Or stream a custom request:
```bash
PYTHONPATH=src /opt/homebrew/bin/python3.12 -m st_bic.cli demo \
  --query "black running shoes — no wait, white running shoes size nine under 2000 from nike" \
  --target-sku SHO-005
```

---

## 4. Repository Structure & Reports

- [agent.py](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/agent.py) — Official competition adapter (`Agent(tools)` with `start`, `observe`, `finish`)
- [PRD.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/PRD.md) — Product Requirements Document baseline
- [config/default.toml](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/config/default.toml) — Tunable thresholds ($\tau = 0.08$, prefetch trigger, top-$K$, tri-gram similarity & margin, Beta priors)
- [config/aliases.json](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/config/aliases.json) — Multi-word slot aliases and code-mixed vocabulary
- [reports/official_evaluator_audit.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/official_evaluator_audit.md) — Official `evaluate.py` / `search.py` contract audit
- [reports/official_benchmark_summary.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/official_benchmark_summary.md) — Official 300-request benchmark results (SCORE 44.4 vs baseline 20.0, 100% accuracy, 0 wrong commits)
- [reports/correction_robustness.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/correction_robustness.md) — Mid-sentence correction, late-constraint, and code-mixed safety analysis
- [reports/latency_profile.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/latency_profile.md) — Per-word streaming latency percentiles on `dev.jsonl`
- [reports/official_results.jsonl](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/official_results.jsonl) — Per-request official evaluator output log
- [reports/repository_audit.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/repository_audit.md) — Milestone 0 workspace and starter-kit audit
- [reports/evaluator_contract.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/evaluator_contract.md) — Official evaluator & search adapter contract specification
- [reports/architecture.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/architecture.md) — System architecture diagram, module map, and <=500-word competition abstract
- [reports/benchmark_summary.md](file:///Users/sunnypandey/My%20project%20(3)/Assets/agent_X/reports/benchmark_summary.md) — Earlier synthetic validation & stage latency summary
