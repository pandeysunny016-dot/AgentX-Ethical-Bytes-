# Milestone 0: Repository Audit Report

**Date**: 30 November 2026  
**Workspace**: `/Users/sunnypandey/My project (3)/Assets/agent_X`  
**Selected Python Runtime**: `/opt/homebrew/bin/python3.12` (Python 3.12)

---

## 1. Initial Repository State
At the start of Milestone 0, `/Users/sunnypandey/My project (3)/Assets/agent_X` was an empty directory (`0` files).

## 2. Official Starter-Kit File Check
Per Section 0 and Section 2 of the PRD, we checked for the four official Techfest AgentX Challenge 1 starter-kit files:

| Starter-Kit File | Expected Location | Status | Action Taken |
| :--- | :--- | :--- | :--- |
| `catalogue.csv` | Workspace root or `data/catalogue.csv` | **Absent** | Activated Missing-Input Policy; created clearly labeled synthetic fixture `tests/fixtures/synthetic_catalogue.csv` (120 diverse SKUs across categories, colours, sizes, prices, and brands) |
| `search.py` | Workspace root | **Absent** | Created `src/st_bic/search_adapter.py` which auto-imports official `search.py` when present and falls back to a deterministic local catalogue search implementation |
| `dev.jsonl` | Workspace root or `data/dev.jsonl` | **Absent** | Created clearly labeled synthetic fixture `tests/fixtures/synthetic_dev.jsonl` (60 streaming requests covering normal flows, late constraints, budget variants, typos, and mid-stream corrections) |
| `evaluate.py` | Workspace root | **Absent** | Created `src/st_bic/evaluator_adapter.py` which auto-detects and delegates to official `evaluate.py` when present, and provides a transparent contract harness (`WaitUntilEndBaseline` vs `STBICAgent`) for verification on synthetic fixtures |

## 3. Environment & Dependency Audit
- **Python**: `/opt/homebrew/bin/python3.12` is available and supports modern `dataclass`, type union syntax (`str | None`), and `tomllib` out of the box.
- **External Libraries**: The sandboxed environment has standard library packages only (`pip`, `setuptools`, `wheel`).
- **Architectural Consequence**: All core ST-BIC components (`catalogue`, `normalization`, `alias_index`, `indexes`, `parser`, `corrections`, `candidates`, `prefetch`, `risk`, `commitment`, `stream`, `telemetry`, `metrics`, `cli`) and test suites are engineered with **zero external runtime dependencies**, using pure Python 3.12 standard library modules (`tomllib`, `csv`, `json`, `unicodedata`, `math`, `concurrent.futures`, `collections`, `unittest`).

## 4. Confirmed Facts vs. Explicit Assumptions

### Confirmed Facts
1. Python 3.12 runs natively in the workspace.
2. The PRD requires 5 product constraint slots: `category`, `colour`, `size`, `budget` (over numeric `price`), and `brand`.
3. Requests stream one word at a time and may contain mid-stream corrections (`no wait`, `actually`, `scratch that`, `instead`, `make that`, `not ...`, `forget the ...`) and late constraints.
4. No hosted LLM call is permitted on the per-token critical path.

### Explicit Assumptions (Isolated Behind Adapters)
1. **Catalogue Columns**: Official `catalogue.csv` may name its identifier column `sku`, `id`, or `product_id`, and colour column `colour` or `color`. `CatalogueLoader` normalizes these header variants automatically.
2. **Budget Inclusivity**: `under X` / `below X` / `less than X` defaults to strict `< X` (with configurable `include_maximum` flag in `config/default.toml` so it can be toggled if official `evaluate.py` uses `<= X`).
3. **Commit Irreversibility**: By default, `CommitmentGate` treats the first emitted `COMMIT` as final and irreversible (`allow_commit_revision = false`), which is the safest policy against heavy wrong-commit penalties.
