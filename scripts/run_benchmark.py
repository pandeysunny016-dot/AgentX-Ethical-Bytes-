"""Run ST-BIC benchmark comparison against baseline and write structured JSONL traces."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.cli import run_cli_benchmark
from st_bic.evaluator_adapter import (
    evaluate_requests,
    load_dev_requests,
    resolve_starter_files,
)
from st_bic.stream import STBICStreamEngine


def main() -> None:
    cat_path, dev_path, is_synthetic = resolve_starter_files(ROOT)
    requests = load_dev_requests(dev_path)
    engine = STBICStreamEngine.from_paths(
        catalogue_path=cat_path,
        aliases_path=ROOT / "config" / "aliases.json",
        config_path=ROOT / "config" / "default.toml",
    )
    engine.risk_estimator.fit_priors_from_dev_requests(requests)

    out_dir = ROOT / "experiments" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)

    run_cli_benchmark(ROOT, output_json=str(out_dir / "st_bic_run.json"))

    # Save full token-level JSONL trace for ST-BIC
    _, _ = evaluate_requests(
        engine,
        requests,
        is_synthetic_fixture=is_synthetic,
        baseline_wait_until_end=False,
    )
    trace_path = engine.telemetry.write_jsonl(out_dir / "token_traces.jsonl")
    print(f"\nSaved per-token JSONL trace ({len(engine.telemetry.events)} token events) to: {trace_path}")


if __name__ == "__main__":
    main()
