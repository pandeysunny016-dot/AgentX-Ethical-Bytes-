"""Official evaluator integration and dataset loader (FR-15)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from st_bic.metrics import BenchmarkSummaryMetrics, compute_benchmark_metrics
from st_bic.risk import PrefixFeatureVector
from st_bic.stream import RequestRunOutcome, STBICStreamEngine


def resolve_starter_files(
    workspace_root: str | Path,
    catalogue_override: str | Path | None = None,
    dev_override: str | Path | None = None,
) -> tuple[Path, Path, bool]:
    """Locate official catalogue.csv and dev.jsonl or fall back to synthetic fixtures."""
    root = Path(workspace_root)

    # 1. Catalogue
    cat_candidates = []
    if catalogue_override:
        cat_candidates.append(Path(catalogue_override))
    cat_candidates.extend(
        [
            root / "catalogue.csv",
            root / "data" / "catalogue.csv",
            root / "tests" / "fixtures" / "synthetic_catalogue.csv",
        ]
    )
    cat_path = next((p for p in cat_candidates if p.exists() and p.is_file()), None)
    if cat_path is None:
        raise FileNotFoundError(f"No catalogue file found in candidates: {cat_candidates}")

    # 2. Dev JSONL
    dev_candidates = []
    if dev_override:
        dev_candidates.append(Path(dev_override))
    dev_candidates.extend(
        [
            root / "dev.jsonl",
            root / "data" / "dev.jsonl",
            root / "tests" / "fixtures" / "synthetic_dev.jsonl",
        ]
    )
    dev_path = next((p for p in dev_candidates if p.exists() and p.is_file()), None)
    if dev_path is None:
        raise FileNotFoundError(f"No dev.jsonl file found in candidates: {dev_candidates}")

    is_synthetic = (
        "synthetic" in cat_path.name.lower() or "synthetic" in dev_path.name.lower()
    )
    return cat_path, dev_path, is_synthetic


def load_dev_requests(jsonl_path: str | Path) -> list[dict[str, Any]]:
    """Load and normalize request records from dev.jsonl."""
    path = Path(jsonl_path)
    requests: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for idx, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)
            req_id = str(
                raw.get("request_id") or raw.get("id") or raw.get("query_id") or f"REQ-{idx:04d}"
            )
            query = raw.get("query") or raw.get("text") or raw.get("request") or raw.get("tokens") or ""
            if isinstance(query, list):
                query = " ".join(str(t) for t in query)
            target_sku = str(
                raw.get("target_sku")
                or raw.get("target_product")
                or raw.get("sku")
                or raw.get("target")
                or ""
            )
            filters = raw.get("filters") or raw.get("constraints") or {}
            requests.append(
                {
                    "request_id": req_id,
                    "query": query,
                    "target_sku": target_sku,
                    "filters": filters,
                    "raw": raw,
                }
            )
    return requests


def generate_prefix_training_examples(
    engine: STBICStreamEngine,
    requests: list[dict[str, Any]],
) -> list[PrefixFeatureVector]:
    """Generate prefix-level feature vectors strictly without future leakage (Section 9.4)."""
    examples: list[PrefixFeatureVector] = []
    for req in requests:
        req_id = str(req["request_id"])
        target_sku = str(req["target_sku"])
        words = str(req["query"]).split()
        n = len(words)

        engine.start_request()
        for idx, word in enumerate(words):
            is_eos = idx == (n - 1)
            parse_res = engine.parser.ingest_token(idx, word, is_end_of_stream=is_eos)
            slot_state = engine.parser.slot_state
            pool = engine.candidate_engine.compute_candidates(slot_state)
            ranked = engine.ranker.rank(slot_state, pool.candidates)
            winner_prod = ranked.winner.product if ranked.winner else None

            feat, _, _ = engine.risk_estimator.extract_features(
                request_id=req_id,
                token_index=idx,
                slot_state=slot_state,
                candidate_skus=pool.candidates,
                winner=winner_prod,
                parser_confidence=parse_res.parser_confidence,
                is_correction_pending=parse_res.is_correction_pending,
                has_pending_buffer=parse_res.has_pending_buffer,
            )
            winner_sku = winner_prod.sku if winner_prod else None
            feat.label_winner_changes = 1 if (winner_sku != target_sku) else 0
            examples.append(feat)
    return examples


def evaluate_requests(
    engine: STBICStreamEngine,
    requests: list[dict[str, Any]],
    is_synthetic_fixture: bool,
    baseline_wait_until_end: bool = False,
    system_name: str | None = None,
) -> tuple[BenchmarkSummaryMetrics, list[RequestRunOutcome]]:
    """Run baseline or ST-BIC across a list of requests and compute aggregate benchmark metrics."""
    engine.telemetry.clear()
    outcomes: list[RequestRunOutcome] = []
    for req in requests:
        out = engine.run_request(
            request_id=str(req["request_id"]),
            query=str(req["query"]),
            baseline_wait_until_end=baseline_wait_until_end,
        )
        outcomes.append(out)

    name = system_name or ("WaitUntilEndBaseline" if baseline_wait_until_end else "ST-BIC")
    tau = 0.0 if baseline_wait_until_end else engine.commitment_gate.threshold_tau
    summary = compute_benchmark_metrics(
        system_name=name,
        outcomes=outcomes,
        dev_requests=requests,
        is_synthetic_fixture=is_synthetic_fixture,
        threshold_tau=tau,
    )
    return summary, outcomes
