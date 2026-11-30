"""Query-level K-fold cross-validation for risk calibration and commitment threshold tau tuning (Sections 9.4, 9.5)."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from st_bic.evaluator_adapter import (
    evaluate_requests,
    generate_prefix_training_examples,
    load_dev_requests,
    resolve_starter_files,
)
from st_bic.risk import evaluate_brier_and_reliability
from st_bic.stream import STBICStreamEngine


def run_kfold_threshold_sweep(k_folds: int = 5) -> dict[str, Any]:
    cat_path, dev_path, is_synthetic = resolve_starter_files(ROOT)
    requests = load_dev_requests(dev_path)
    n = len(requests)

    # Split strictly by request ID into K folds (never splitting prefixes of the same request across folds)
    folds: list[list[dict[str, Any]]] = [[] for _ in range(k_folds)]
    for idx, req in enumerate(requests):
        folds[idx % k_folds].append(req)

    candidate_taus = [0.03, 0.05, 0.08, 0.10, 0.12, 0.15, 0.18, 0.20, 0.25, 0.30, 0.40]
    sweep_results: dict[float, list[dict[str, float]]] = {t: [] for t in candidate_taus}
    fold_brier_scores: list[float] = []
    all_val_examples = []
    all_val_preds: list[float] = []

    for fold_idx in range(k_folds):
        val_reqs = folds[fold_idx]
        train_reqs = [r for i, f in enumerate(folds) if i != fold_idx for r in f]

        engine = STBICStreamEngine.from_paths(
            catalogue_path=cat_path,
            aliases_path=ROOT / "config" / "aliases.json",
            config_path=ROOT / "config" / "default.toml",
        )
        engine.risk_estimator.fit_priors_from_dev_requests(train_reqs)
        train_examples = generate_prefix_training_examples(engine, train_reqs)
        engine.risk_estimator.fit_logistic_calibration(train_examples)

        # Evaluate Brier score on held-out fold
        val_examples = generate_prefix_training_examples(engine, val_reqs)
        assert engine.risk_estimator.calibration_weights is not None
        val_preds = [
            0.65 * engine.risk_estimator.calibration_weights.predict_proba(ex)
            + 0.35 * ex.p_change_hazard_raw
            for ex in val_examples
        ]
        brier_diag = evaluate_brier_and_reliability(val_examples, val_preds)
        fold_brier_scores.append(float(brier_diag["brier_score"]))
        all_val_examples.extend(val_examples)
        all_val_preds.extend(val_preds)

        # Compute baseline accuracy on this held-out fold
        base_summary, _ = evaluate_requests(
            engine, val_reqs, is_synthetic_fixture=is_synthetic, baseline_wait_until_end=True
        )

        # Sweep tau on held-out fold
        for tau in candidate_taus:
            engine.commitment_gate.threshold_tau = tau
            st_summary, _ = evaluate_requests(
                engine, val_reqs, is_synthetic_fixture=is_synthetic, baseline_wait_until_end=False
            )
            sweep_results[tau].append(
                {
                    "fold": float(fold_idx),
                    "baseline_accuracy": base_summary.accuracy,
                    "accuracy": st_summary.accuracy,
                    "wrong_commits": float(st_summary.wrong_commits),
                    "mean_words_saved": st_summary.mean_words_saved,
                    "mean_earliness_fraction": st_summary.mean_earliness_fraction,
                    "mean_wasted_searches": st_summary.mean_wasted_searches,
                }
            )

    overall_reliability = evaluate_brier_and_reliability(all_val_examples, all_val_preds)

    # Aggregate across folds
    aggregated_sweep: list[dict[str, Any]] = []
    best_tau = 0.12
    best_words_saved = -1.0

    for tau in candidate_taus:
        rows = sweep_results[tau]
        mean_base_acc = sum(r["baseline_accuracy"] for r in rows) / k_folds
        mean_acc = sum(r["accuracy"] for r in rows) / k_folds
        total_wrong = int(sum(r["wrong_commits"] for r in rows))
        mean_saved = sum(r["mean_words_saved"] for r in rows) / k_folds
        mean_earliness = sum(r["mean_earliness_fraction"] for r in rows) / k_folds
        mean_wasted = sum(r["mean_wasted_searches"] for r in rows) / k_folds

        meets_accuracy_gate = mean_acc >= mean_base_acc and total_wrong == 0
        if meets_accuracy_gate and mean_saved > best_words_saved:
            best_words_saved = mean_saved
            best_tau = tau

        aggregated_sweep.append(
            {
                "threshold_tau": tau,
                "mean_accuracy": round(mean_acc, 4),
                "mean_baseline_accuracy": round(mean_base_acc, 4),
                "total_wrong_commits_across_folds": total_wrong,
                "mean_words_saved": round(mean_saved, 3),
                "mean_earliness_fraction": round(mean_earliness, 4),
                "mean_wasted_searches": round(mean_wasted, 3),
                "passes_safety_gate": meets_accuracy_gate,
            }
        )

    report = {
        "is_synthetic_fixture": is_synthetic,
        "k_folds": k_folds,
        "total_requests": n,
        "mean_cv_brier_score": round(sum(fold_brier_scores) / k_folds, 5),
        "reliability_diagnostics": overall_reliability,
        "selected_threshold_tau": best_tau,
        "threshold_sweep": aggregated_sweep,
    }

    out_dir = ROOT / "experiments" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "threshold_tuning.json").open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    tag = "[SYNTHETIC FIXTURE]" if is_synthetic else "[OFFICIAL STARTER KIT]"
    print(f"=== {k_folds}-Fold Query-Level Threshold Sweep {tag} ===")
    print(f"Mean Cross-Validated Brier Score: {report['mean_cv_brier_score']:.5f}")
    print(f"Selected Optimal Safe Threshold : tau = {best_tau:.2f}")
    print("-" * 86)
    print(
        f"{'tau':<6} | {'Accuracy':<10} | {'Wrong Commits':<14} | {'Words Saved':<12} | {'Earliness %':<12} | {'Gate':<6}"
    )
    print("-" * 86)
    for row in aggregated_sweep:
        gate_str = "PASS" if row["passes_safety_gate"] else "REJECT"
        print(
            f"{row['threshold_tau']:<6.2f} | "
            f"{row['mean_accuracy'] * 100:<9.2f}% | "
            f"{row['total_wrong_commits_across_folds']:<14d} | "
            f"{row['mean_words_saved']:<12.3f} | "
            f"{row['mean_earliness_fraction'] * 100:<11.2f}% | "
            f"{gate_str:<6}"
        )

    return report


if __name__ == "__main__":
    run_kfold_threshold_sweep()
