"""CLI entry point for ST-BIC benchmark and live streaming demo (FR-17)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from st_bic.evaluator_adapter import (
    evaluate_requests,
    load_dev_requests,
    resolve_starter_files,
)
from st_bic.stream import STBICStreamEngine


def _format_slots(slots: dict[str, object]) -> str:
    return (
        f"category={slots.get('category') or '?'} | "
        f"colour={slots.get('colour') or '?'} | "
        f"size={slots.get('size') or '?'} | "
        f"budget={slots.get('budget') or '?'} | "
        f"brand={slots.get('brand') or '?'}"
    )


def run_cli_demo(
    workspace_root: Path,
    queries: list[tuple[str, str, str | None]] | None = None,
) -> None:
    cat_path, dev_path, is_synthetic = resolve_starter_files(workspace_root)
    engine = STBICStreamEngine.from_paths(
        catalogue_path=cat_path,
        aliases_path=workspace_root / "config" / "aliases.json",
        config_path=workspace_root / "config" / "default.toml",
    )
    dev_reqs = load_dev_requests(dev_path)
    engine.risk_estimator.fit_priors_from_dev_requests(dev_reqs)

    banner_tag = "[SYNTHETIC FIXTURE — NOT OFFICIAL STARTER DATA]" if is_synthetic else "[OFFICIAL STARTER DATA]"
    print("=" * 88)
    print(f"ST-BIC Live Token-by-Token Streaming Demo {banner_tag}")
    print(f"Catalogue: {cat_path.name} ({len(engine.catalogue_report.products)} products)")
    print(f"Threshold tau: {engine.commitment_gate.threshold_tau:.2f} | Prefetch trigger: <= {engine.prefetch_manager.candidate_trigger_threshold} candidates")
    print("=" * 88)

    demo_cases = queries or [
        (
            "DEMO-1 (Progressive Early Commit)",
            "black running shoes size nine under two thousand from nike please",
            "SHO-001",
        ),
        (
            "DEMO-2 (Mid-Stream Colour Correction & Cache Invalidation)",
            "black running shoes — no wait, white running shoes size nine under 2000 from nike",
            "SHO-005",
        ),
        (
            "DEMO-3 (Brand Correction 'scratch that')",
            "nike sneakers scratch that adidas white sneakers size nine under two thousand",
            "SNK-002",
        ),
    ]

    for title, query_text, target_sku in demo_cases:
        print(f"\n>>> {title}")
        print(f"Full Query : \"{query_text}\"")
        if target_sku:
            print(f"Target SKU : {target_sku}")
        print("-" * 88)

        prev_cands = len(engine.indexes.universe)
        out = engine.run_request(request_id=title.split()[0], query=query_text)

        for tr in out.traces:
            tok_num = tr.token_index + 1
            print(f"TOKEN {tok_num:02d}: \"{tr.raw_token}\"")
            print(f"  slots     : {_format_slots(tr.active_slots)} (v={tr.state_version})")
            if tr.slot_updates:
                for up in tr.slot_updates:
                    print(
                        f"  operation : {up['op_type']} slot={up['slot']} "
                        f"({up['old_value']} -> {up['new_value']}) via \"{up['source_text']}\""
                    )
            print(f"  candidates: {prev_cands} -> {tr.candidate_count} (top={tr.top_candidates[:3]})")
            print(
                f"  prefetch  : {tr.prefetch_status} | current winner: {tr.current_winner_sku or 'NONE'} "
                f"| searches={tr.searches_used} (dup_saved={tr.duplicate_avoided}, stale_drop={tr.stale_discarded})"
            )
            p_str = f"{tr.p_winner_changes:.4f}" if tr.p_winner_changes is not None else "N/A"
            tau_str = f"{tr.threshold_tau:.2f}" if tr.threshold_tau is not None else "N/A"
            print(
                f"  risk gate : P(winner changes)={p_str} | threshold={tau_str} | "
                f"DECISION={tr.decision_action}"
                + (f" -> {tr.committed_sku}" if tr.decision_action in ("COMMIT", "FINALIZE") else "")
                + f" ({tr.total_latency_ms:.3f} ms)"
            )
            prev_cands = tr.candidate_count

        status_match = (
            f"MATCHED ({out.selected_sku} == {target_sku})"
            if (target_sku and out.selected_sku == target_sku)
            else f"Selected={out.selected_sku}"
        )
        print("-" * 88)
        print(
            f"SUMMARY: Final SKU={out.selected_sku} [{status_match}] | "
            f"Committed at token {(out.commit_token_index or 0) + 1}/{out.total_tokens} "
            f"(Words saved={out.words_saved}, Earliness={out.earliness_fraction * 100:.1f}%) | "
            f"Searches={out.total_searches} (Wasted={out.wasted_searches})"
        )


def run_cli_benchmark(workspace_root: Path, output_json: str | None = None) -> None:
    cat_path, dev_path, is_synthetic = resolve_starter_files(workspace_root)
    requests = load_dev_requests(dev_path)
    engine = STBICStreamEngine.from_paths(
        catalogue_path=cat_path,
        aliases_path=workspace_root / "config" / "aliases.json",
        config_path=workspace_root / "config" / "default.toml",
    )
    engine.risk_estimator.fit_priors_from_dev_requests(requests)

    base_metrics, _ = evaluate_requests(
        engine, requests, is_synthetic_fixture=is_synthetic, baseline_wait_until_end=True
    )
    st_metrics, _ = evaluate_requests(
        engine, requests, is_synthetic_fixture=is_synthetic, baseline_wait_until_end=False
    )

    tag = "[SYNTHETIC FIXTURE]" if is_synthetic else "[OFFICIAL STARTER BENCHMARK]"
    print(f"\n=== Benchmark Summary {tag} ({len(requests)} requests) ===")
    print(
        f"{'Metric':<32} | {'Wait-Until-End Baseline':<24} | {'ST-BIC (tau=' + str(st_metrics.threshold_tau) + ')':<24}"
    )
    print("-" * 86)
    rows = [
        ("Accuracy", f"{base_metrics.accuracy * 100:.2f}%", f"{st_metrics.accuracy * 100:.2f}%"),
        ("Wrong Commits", f"{base_metrics.wrong_commits}", f"{st_metrics.wrong_commits}"),
        ("Early Commits", f"{base_metrics.early_commit_count}/{base_metrics.total_requests}", f"{st_metrics.early_commit_count}/{st_metrics.total_requests}"),
        ("Mean Commit Word Index (0-based)", f"{base_metrics.mean_commit_token_index:.2f}", f"{st_metrics.mean_commit_token_index:.2f}"),
        ("Mean Words Saved (Earliness)", f"{base_metrics.mean_words_saved:.2f}", f"{st_metrics.mean_words_saved:.2f}"),
        ("Mean Earliness Fraction", f"{base_metrics.mean_earliness_fraction * 100:.2f}%", f"{st_metrics.mean_earliness_fraction * 100:.2f}%"),
        ("Mean Searches / Request", f"{base_metrics.mean_searches_per_request:.2f}", f"{st_metrics.mean_searches_per_request:.2f}"),
        ("Mean Wasted Searches / Request", f"{base_metrics.mean_wasted_searches:.2f}", f"{st_metrics.mean_wasted_searches:.2f}"),
        ("Duplicate Searches Avoided", f"{base_metrics.duplicate_searches_avoided}", f"{st_metrics.duplicate_searches_avoided}"),
        ("Correction Success Rate", f"{base_metrics.correction_success_rate * 100:.1f}%", f"{st_metrics.correction_success_rate * 100:.1f}%"),
        ("p50 Token Latency (ms)", f"{base_metrics.p50_token_latency_ms:.4f}", f"{st_metrics.p50_token_latency_ms:.4f}"),
        ("p95 Token Latency (ms)", f"{base_metrics.p95_token_latency_ms:.4f}", f"{st_metrics.p95_token_latency_ms:.4f}"),
    ]
    for label, b_val, s_val in rows:
        print(f"{label:<32} | {b_val:<24} | {s_val:<24}")

    if output_json:
        out_path = Path(output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as f:
            json.dump(
                {
                    "is_synthetic_fixture": is_synthetic,
                    "baseline": base_metrics.to_dict(),
                    "st_bic": st_metrics.to_dict(),
                },
                f,
                indent=2,
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="st-bic", description="ST-BIC Streaming Product Selection Engine")
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Run live token-by-token streaming CLI demo")
    p_demo.add_argument("--query", type=str, default=None, help="Custom query string to stream")
    p_demo.add_argument("--target-sku", type=str, default=None, help="Optional expected target SKU")

    p_bench = sub.add_parser("benchmark", help="Run baseline vs ST-BIC benchmark comparison")
    p_bench.add_argument("--output", type=str, default=None, help="Optional JSON output path")

    args = parser.parse_args(argv)
    workspace_root = Path(__file__).resolve().parents[2]

    if args.command == "demo":
        custom = [("CUSTOM-QUERY", args.query, args.target_sku)] if args.query else None
        run_cli_demo(workspace_root, queries=custom)
        return 0
    if args.command == "benchmark":
        run_cli_benchmark(workspace_root, output_json=args.output)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
