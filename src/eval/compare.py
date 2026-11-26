"""Print markdown tables comparing saved eval runs, so docs quote run files, not memory.

Usage:  python -m src.eval.compare RUN.json [RUN.json ...] [--questions q02,q21]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.eval.metrics import mrr_at_k, recall_at_k

COLS = [("recall@5", "recall@5", 3), ("mrr@5", "MRR@5", 3), ("refusal_accuracy", "refusal acc", 3),
        ("citation_validity", "citation validity", 3), ("cost_usd_mean", "cost/q USD", 4),
        ("retrieval_latency_s_mean", "retrieval s (mean)", 3), ("latency_s_p50", "p50 s", 2),
        ("latency_s_p95", "p95 s", 2)]


def _f(v, d):
    return "n/a" if v is None else f"{v:.{d}f}"


def metrics_table(runs: list[tuple[str, dict]]) -> str:
    lines = ["| Run | n | " + " | ".join(c[1] for c in COLS) + " |",
             "| --- | --- |" + " --- |" * len(COLS)]
    for name, d in runs:
        s = dict(d["summary"])
        if s.get("mrr@5") is None:  # runs saved before MRR existed: compute from stored results
            vals = [m for m in (mrr_at_k(r["expected_report_ids"], r["retrieved_report_ids"])
                                for r in d["results"]) if m is not None]
            s["mrr@5"] = sum(vals) / len(vals)
        lines.append(f"| {name} | {s['n']} | " + " | ".join(_f(s.get(k), p) for k, _, p in COLS) + " |")
    return "\n".join(lines)


def question_table(runs: list[tuple[str, dict]], qids: list[str]) -> str:
    lines = ["| Question | Run | retrieved (top 5) | recall@5 | MRR@5 | refused |", "| --- | --- | --- | --- | --- | --- |"]
    for q in qids:
        for name, d in runs:
            r = next((x for x in d["results"] if x["id"] == q), None)
            if r is None:
                continue
            ret = ", ".join(r["retrieved_report_ids"])
            lines.append(f"| {q} | {name} | {ret} | {_f(recall_at_k(r['expected_report_ids'], r['retrieved_report_ids']), 2)}"
                         f" | {_f(mrr_at_k(r['expected_report_ids'], r['retrieved_report_ids']), 2)} | {r.get('refused', 'n/a')} |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--questions")
    a = ap.parse_args()
    runs = [(p.stem, json.loads(p.read_text(encoding="utf-8"))) for p in a.runs]
    print(metrics_table(runs))
    if a.questions:
        print()
        print(question_table(runs, a.questions.split(",")))


if __name__ == "__main__":
    main()
