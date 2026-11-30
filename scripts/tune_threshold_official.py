"""Query-level K-fold threshold sweep scored with the OFFICIAL evaluate.py formula (Phase 5).

For each fold: pick the tau that maximises the official SCORE on the other K-1 folds
(subject to zero wrong commits and accuracy >= baseline), then report the held-out
score for that tau. Folds split by request id, so no prefix of a held-out request is
ever used for selection. evaluate.py is imported, never modified.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import evaluate  # official harness (unmodified)
from agent import Agent

TAUS = [0.01, 0.02, 0.05, 0.08, 0.12, 0.16, 0.20, 0.30]
K = 5


def make_agent_cls(tau: float):
    class TunedAgent(Agent):
        def __init__(self, tools):
            super().__init__(tools)
            self.engine.commitment_gate.threshold_tau = tau

    return TunedAgent


def main() -> None:
    with open(ROOT / "dev.jsonl", encoding="utf-8") as fh:
        reqs = [json.loads(l) for l in fh if l.strip()]
    folds = [reqs[i::K] for i in range(K)]

    # Per-request results for every tau (score is additive per request, so compute once)
    per_tau: dict[float, dict[str, dict]] = {}
    for tau in TAUS:
        results, _ = evaluate.run(make_agent_cls(tau), reqs)
        per_tau[tau] = {r["id"]: r for r in results}
    base_results, _ = evaluate.run(evaluate.BaselineAgent, reqs)
    base_by_id = {r["id"]: r for r in base_results}

    def summ(tau_rows):
        return evaluate.summarise(tau_rows)

    full = []
    for tau in TAUS:
        s = summ(list(per_tau[tau].values()))
        full.append({"tau": tau, **{k: s[k] for k in ("accuracy", "wrong_commits", "early_share", "wasted", "score")}})

    fold_rows = []
    for i, held in enumerate(folds):
        train = [r for j, f in enumerate(folds) if j != i for r in f]
        train_ids = [r["id"] for r in train]
        held_ids = [r["id"] for r in held]
        base_acc = summ([base_by_id[x] for x in train_ids])["accuracy"]
        best_tau, best_score = None, -1e9
        for tau in TAUS:
            s = summ([per_tau[tau][x] for x in train_ids])
            if s["wrong_commits"] == 0 and s["accuracy"] >= base_acc and s["score"] > best_score:
                best_tau, best_score = tau, s["score"]
        if best_tau is None:
            best_tau = min(TAUS)
        h = summ([per_tau[best_tau][x] for x in held_ids])
        fold_rows.append({"fold": i, "selected_tau": best_tau, "train_score": round(best_score, 2),
                          "heldout_score": round(h["score"], 2), "heldout_wrong": h["wrong_commits"],
                          "heldout_accuracy": h["accuracy"]})

    report = {"k_folds": K, "sweep_full_dev": full, "cross_validation": fold_rows,
              "mean_heldout_score": round(sum(r["heldout_score"] for r in fold_rows) / K, 2)}
    out = ROOT / "experiments" / "results" / "official_threshold_cv.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))

    print("tau    acc    wrong  early%  wasted  SCORE")
    for r in full:
        print(f"{r['tau']:<6} {r['accuracy']:.3f}  {r['wrong_commits']:<5}  {r['early_share']:.1%}  {r['wasted']:.2f}    {r['score']:.2f}")
    print("\nfold  tau   train   heldout  wrong")
    for r in fold_rows:
        print(f"{r['fold']:<5} {r['selected_tau']:<5} {r['train_score']:<7} {r['heldout_score']:<8} {r['heldout_wrong']}")
    print(f"mean held-out SCORE: {report['mean_heldout_score']}")


if __name__ == "__main__":
    main()
