"""Profile per-stage and end-to-end token latency across cold and warm runs (Milestone 7)."""
from __future__ import annotations

import json
from pathlib import Path
import platform
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.evaluator_adapter import (
    evaluate_requests,
    load_dev_requests,
    resolve_starter_files,
)
from st_bic.metrics import _percentile
from st_bic.stream import STBICStreamEngine


def main() -> None:
    cat_path, dev_path, is_synthetic = resolve_starter_files(ROOT)
    requests = load_dev_requests(dev_path)

    t_init_start = time.perf_counter()
    engine = STBICStreamEngine.from_paths(
        catalogue_path=cat_path,
        aliases_path=ROOT / "config" / "aliases.json",
        config_path=ROOT / "config" / "default.toml",
    )
    engine.risk_estimator.fit_priors_from_dev_requests(requests)
    cold_startup_ms = (time.perf_counter() - t_init_start) * 1000.0

    # Cold pass
    _, cold_outcomes = evaluate_requests(
        engine, requests, is_synthetic_fixture=is_synthetic, baseline_wait_until_end=False
    )
    cold_tok_lats = sorted(lat for o in cold_outcomes for lat in o.token_latencies_ms)

    # Warm passes (5 iterations)
    warm_tok_lats: list[float] = []
    stage_lats: dict[str, list[float]] = {
        "parse_ms": [],
        "candidates_ms": [],
        "search_ms": [],
        "risk_gate_ms": [],
    }
    for _ in range(5):
        _, outs = evaluate_requests(
            engine, requests, is_synthetic_fixture=is_synthetic, baseline_wait_until_end=False
        )
        for o in outs:
            warm_tok_lats.extend(o.token_latencies_ms)
            for tr in o.traces:
                for k, v in tr.stage_timings_ms.items():
                    stage_lats[k].append(v)

    warm_tok_lats.sort()
    stage_summary = {}
    for stage_name, vals in stage_lats.items():
        s_vals = sorted(vals)
        stage_summary[stage_name] = {
            "p50_ms": round(_percentile(s_vals, 0.50), 4),
            "p95_ms": round(_percentile(s_vals, 0.95), 4),
            "mean_ms": round(sum(s_vals) / max(1, len(s_vals)), 4),
        }

    profile_report = {
        "environment": {
            "os": platform.platform(),
            "python_version": platform.python_version(),
            "processor": platform.processor(),
        },
        "is_synthetic_fixture": is_synthetic,
        "catalogue_size": len(engine.catalogue_report.products),
        "cold_index_build_startup_ms": round(cold_startup_ms, 3),
        "cold_token_latency": {
            "p50_ms": round(_percentile(cold_tok_lats, 0.50), 4),
            "p95_ms": round(_percentile(cold_tok_lats, 0.95), 4),
            "mean_ms": round(sum(cold_tok_lats) / max(1, len(cold_tok_lats)), 4),
        },
        "warm_token_latency": {
            "p50_ms": round(_percentile(warm_tok_lats, 0.50), 4),
            "p95_ms": round(_percentile(warm_tok_lats, 0.95), 4),
            "mean_ms": round(sum(warm_tok_lats) / max(1, len(warm_tok_lats)), 4),
        },
        "stage_breakdown_warm": stage_summary,
    }

    out_dir = ROOT / "experiments" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "latency_profile.json").open("w", encoding="utf-8") as f:
        json.dump(profile_report, f, indent=2)

    print("=== ST-BIC Latency Profile ===")
    print(json.dumps(profile_report, indent=2))


if __name__ == "__main__":
    main()
