"""Aggregate benchmark metrics computation (FR-16, Section 2.2)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from st_bic.stream import RequestRunOutcome


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * q
    low = int(pos)
    high = min(len(sorted_vals) - 1, low + 1)
    frac = pos - low
    return sorted_vals[low] * (1.0 - frac) + sorted_vals[high] * frac


@dataclass
class BenchmarkSummaryMetrics:
    system_name: str
    is_synthetic_fixture: bool
    total_requests: int
    correct_requests: int
    accuracy: float
    wrong_commits: int
    wrong_commit_rate: float
    early_commit_count: int
    no_early_commit_count: int
    mean_commit_token_index: float
    mean_words_saved: float
    mean_earliness_fraction: float
    mean_searches_per_request: float
    median_searches_per_request: float
    p95_searches_per_request: float
    mean_wasted_searches: float
    wasted_search_rate: float
    duplicate_searches_avoided: int
    stale_searches_discarded: int
    correction_requests_total: int
    correction_success_rate: float
    late_constraint_requests_total: int
    late_constraint_success_rate: float
    p50_token_latency_ms: float
    p95_token_latency_ms: float
    mean_request_latency_ms: float
    threshold_tau: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_benchmark_metrics(
    system_name: str,
    outcomes: list[RequestRunOutcome],
    dev_requests: list[dict[str, Any]],
    is_synthetic_fixture: bool,
    threshold_tau: float | None = None,
) -> BenchmarkSummaryMetrics:
    target_by_id = {str(r["request_id"]): str(r.get("target_sku") or "") for r in dev_requests}
    n = len(outcomes)
    if n == 0:
        raise ValueError("Cannot compute benchmark metrics on empty outcome list.")

    correct = 0
    wrong_commits = 0
    early_commits = 0
    no_early_commits = 0
    commit_indices: list[float] = []
    words_saved_list: list[float] = []
    earliness_fracs: list[float] = []
    searches_list: list[float] = []
    wasted_list: list[float] = []
    total_dup_avoided = 0
    total_stale_discarded = 0
    all_token_latencies: list[float] = []
    request_latencies: list[float] = []

    corr_total = 0
    corr_correct = 0
    late_total = 0
    late_correct = 0

    correction_Phrases = ("no wait", "scratch that", "actually", "instead", "make that", "not ", "forget the")

    for out in outcomes:
        target_sku = target_by_id.get(out.request_id, "")
        is_correct = out.selected_sku == target_sku and target_sku != ""
        if is_correct:
            correct += 1

        if out.committed_early:
            early_commits += 1
            if not is_correct:
                wrong_commits += 1
        else:
            no_early_commits += 1

        c_idx = out.commit_token_index if out.commit_token_index is not None else (out.total_tokens - 1)
        commit_indices.append(float(c_idx))

        # Only award earliness credit when the committed SKU is correct (Section 2.2)
        if is_correct:
            words_saved_list.append(float(out.words_saved))
            earliness_fracs.append(float(out.earliness_fraction))
        else:
            words_saved_list.append(0.0)
            earliness_fracs.append(0.0)

        searches_list.append(float(out.total_searches))
        wasted_list.append(float(out.wasted_searches))
        total_dup_avoided += out.duplicate_avoided
        total_stale_discarded += out.stale_discarded
        all_token_latencies.extend(out.token_latencies_ms)
        request_latencies.append(sum(out.token_latencies_ms))

        q_lower = out.query.lower()
        if any(marker in q_lower for marker in correction_Phrases):
            corr_total += 1
            if is_correct:
                corr_correct += 1
        if "between " in q_lower or q_lower.find("under ") > len(q_lower) // 2:
            late_total += 1
            if is_correct:
                late_correct += 1

    sorted_searches = sorted(searches_list)
    sorted_tok_lat = sorted(all_token_latencies)
    total_searches_sum = sum(searches_list)
    total_wasted_sum = sum(wasted_list)

    return BenchmarkSummaryMetrics(
        system_name=system_name,
        is_synthetic_fixture=is_synthetic_fixture,
        total_requests=n,
        correct_requests=correct,
        accuracy=round(correct / n, 4),
        wrong_commits=wrong_commits,
        wrong_commit_rate=round(wrong_commits / n, 4),
        early_commit_count=early_commits,
        no_early_commit_count=no_early_commits,
        mean_commit_token_index=round(sum(commit_indices) / n, 3),
        mean_words_saved=round(sum(words_saved_list) / n, 3),
        mean_earliness_fraction=round(sum(earliness_fracs) / n, 4),
        mean_searches_per_request=round(total_searches_sum / n, 3),
        median_searches_per_request=round(_percentile(sorted_searches, 0.50), 3),
        p95_searches_per_request=round(_percentile(sorted_searches, 0.95), 3),
        mean_wasted_searches=round(total_wasted_sum / n, 3),
        wasted_search_rate=round(
            (total_wasted_sum / total_searches_sum) if total_searches_sum > 0 else 0.0, 4
        ),
        duplicate_searches_avoided=total_dup_avoided,
        stale_searches_discarded=total_stale_discarded,
        correction_requests_total=corr_total,
        correction_success_rate=round((corr_correct / corr_total) if corr_total > 0 else 1.0, 4),
        late_constraint_requests_total=late_total,
        late_constraint_success_rate=round(
            (late_correct / late_total) if late_total > 0 else 1.0, 4
        ),
        p50_token_latency_ms=round(_percentile(sorted_tok_lat, 0.50), 4),
        p95_token_latency_ms=round(_percentile(sorted_tok_lat, 0.95), 4),
        mean_request_latency_ms=round(sum(request_latencies) / n, 4),
        threshold_tau=threshold_tau,
    )
