"""Run the Wait-Until-End baseline on dev.jsonl (or synthetic fixture when absent)."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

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
    summary, _ = evaluate_requests(
        engine,
        requests,
        is_synthetic_fixture=is_synthetic,
        baseline_wait_until_end=True,
        system_name="WaitUntilEndBaseline",
    )

    out_dir = ROOT / "experiments" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "baseline_run.json"
    with out_file.open("w", encoding="utf-8") as f:
        json.dump(summary.to_dict(), f, indent=2)

    tag = "[SYNTHETIC FIXTURE]" if is_synthetic else "[OFFICIAL STARTER KIT]"
    print(f"Baseline Run Complete {tag}:")
    print(json.dumps(summary.to_dict(), indent=2))


if __name__ == "__main__":
    main()
