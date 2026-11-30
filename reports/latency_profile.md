# Per-Word Streaming Latency Profile

**Measured On**: Full 300-request `dev.jsonl` (3,987 total observed words) via `evaluate.run(Agent, reqs)`  
**Environment**: Python 3.12 (`/opt/homebrew/bin/python3.12`), macOS, standard library only (no external network or LLM calls).

---

## 1. Measured End-to-End Per-Word Latency (`Agent.observe(word)`)

| Statistic | Latency (ms / word) |
| :--- | :---: |
| **Mean** | **0.0658 ms** (reported `0.07 ms/word` by `evaluate.py`) |
| **Median (p50)** | **0.0450 ms** |
| **95th Percentile (p95)** | **0.2768 ms** (reported `0.28 ms` by `evaluate.py`) |
| **99th Percentile (p99)** | **0.3138 ms** |
| **Max** | **4.2608 ms** |

---

## 2. Why Streaming Latency Remains Sub-Millisecond

- **Startup index build (`Agent.__init__`)**: Loads `catalogue.csv` (1,074 products) and builds inverted slot indexes, phrase tries, and tri-gram postings once at initialization.
- **Per-word `observe(word)`**:
  - Normalization & phrase-trie lookup run in $O(L)$ token transitions.
  - Candidate narrowing intersects precomputed `frozenset` / `set` inverted indexes smallest-set-first.
  - `tools.search()` is called **at most once** during `observe()` (only when the commitment gate fires) and reused in `finish()` if the final constraint signature matches (`1.01` mean searches/request across all 300 requests).
