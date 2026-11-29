# Milestone 0: Evaluator Contract & Integration Seam Specification

**Status**: Missing-Input Policy Active (Official `evaluate.py` and `search.py` not yet present in workspace)

---

## 1. Purpose
Per PRD Section 0 and Section 14 (Milestone 0), this document specifies:
1. How `ST-BIC` interfaces with the external evaluator and local search script.
2. How the adapter layer (`src/st_bic/search_adapter.py` and `src/st_bic/evaluator_adapter.py`) automatically binds to the official `evaluate.py` and `search.py` as soon as they are dropped into the workspace.
3. The exact contract used by our verification harness on synthetic fixtures while official files are absent.

---

## 2. Official File Discovery Order
At runtime, ST-BIC searches for starter-kit files in the following order:
1. Explicit CLI/config path (`--catalogue`, `--dev`, `--search-module`, `--evaluate-module`).
2. Workspace root (`/Users/sunnypandey/My project (3)/Assets/agent_X/{catalogue.csv, dev.jsonl, search.py, evaluate.py}`).
3. `data/` directory (`data/catalogue.csv`, `data/dev.jsonl`).
4. Synthetic fallback fixtures (`tests/fixtures/synthetic_catalogue.csv`, `tests/fixtures/synthetic_dev.jsonl`) — **always tagged with `is_synthetic_fixture = true` in telemetry and reports**.

---

## 3. Search Adapter Contract (`src/st_bic/search_adapter.py`)
- **Official Hook**: If `search.py` exists in the workspace or PYTHONPATH, `SearchAdapter` dynamically imports `search` and inspects its public callables (`search(...)`, `search_catalogue(...)`, `query(...)`).
- **Call Accounting**: Every call through `SearchAdapter.execute(signature, filters, candidates, top_k)` increments the per-request search counter:
  - `total_searches`: Total search executions invoked on the underlying search backend.
  - `unique_searches`: Distinct normalized constraint signatures searched.
  - `duplicate_suppressed`: Identical constraint signatures answered from the versioned prefetch cache without re-invoking `search`.
  - `stale_discarded`: Asynchronous or outdated search results rejected due to `state_version` mismatch after a mid-request correction or late constraint.
  - `wasted_searches`: Speculative searches executed before the final state whose top results were invalidated by later constraints or corrections.

---

## 4. Evaluator Contract (`src/st_bic/evaluator_adapter.py`)

### 4.1 Input Stream Contract
Each request in `dev.jsonl` is normalized into a `DevRequest` record:
- `request_id`: Unique string identifier (e.g., `"REQ-001"`).
- `query` / `tokens`: Full text or list of word tokens streamed one token at a time (`token_index = 0, 1, ..., N-1`).
- `target_sku`: Ground-truth target SKU string.
- `target_filters`: Dictionary of ground-truth slot constraints (`category`, `colour`, `size`, `budget`, `brand`).

### 4.2 Per-Token Agent Step Contract
For each incoming token event `StreamEvent(request_id, token_index, raw_token, is_end_of_stream)`:
- The agent processes the token synchronously and returns an `EngineDecision`:
  - `action`: `"WAIT"` | `"PREFETCH"` | `"COMMIT"` | `"FINALIZE"`
  - `sku`: Selected SKU if `action in {"COMMIT", "FINALIZE"}` else `None`
  - `token_index`: 0-based index of the current word
  - `candidate_count`: Size of the active candidate pool
  - `p_winner_changes`: Calibrated probability $P(\text{current\_winner} \neq \text{final\_target\_sku} \mid \text{prefix})$
  - `threshold`: Active commitment threshold $\tau$
  - `state_version`: Monotonically increasing version counter for active constraints
  - `reason_codes`: Tuple of diagnostic strings explaining why the gate waited or committed

### 4.3 Scoring Metrics Contract
When official `evaluate.py` is absent, the contract verification harness measures the four dimensions specified in Section 2.2 of the PRD:
1. **Accuracy**: Fraction of requests where the committed/finalized SKU equals `target_sku`.
2. **Wrong Commits**: Count (and rate) of requests where an early `COMMIT` (before end-of-stream) selected an SKU $\neq \text{target\_sku}$.
3. **Earliness**:
   - `words_saved`: $\max(0, N - 1 - t_{\text{commit}})$ for requests where the committed SKU is correct ($0$ if committed at the final token or if wrong).
   - `earliness_fraction`: $\frac{N - 1 - t_{\text{commit}}}{N}$ averaged across requests.
4. **Wasted Searches**: Average wasted searches per request (searches whose constraint signature was superseded before commit/finalization).
5. **Composite Utility Score (Diagnostic Reference Only)**:
   - Reported alongside raw metrics during threshold sweeps while official `evaluate.py` is absent, strictly constrained by `accuracy >= baseline_accuracy` and minimizing `wrong_commits`.
