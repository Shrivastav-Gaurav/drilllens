"""Print markdown tables comparing saved eval runs, so docs quote run files, not memory.

Usage:  python -m src.eval.compare RUN.json [RUN.json ...] [--questions q02,q21] [--allow-model-mismatch]

Refuses (exit 2) to compare runs whose answers came from different answer models, because
a model change would be mistaken for a retrieval change. Retrieval-only runs never call the
answer model, so they are exempt. The table always shows each run's answer model and judge variant, and any
warning is printed in the output above the table, so a pasted table keeps it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.eval.metrics import mrr_at_k, recall_at_k

COLS = [("recall@5", "recall@5", 3), ("mrr@5", "MRR@5", 3), ("refusal_accuracy", "refusal acc", 3),
        ("citation_validity", "citation validity", 3), ("faithfulness", "faithfulness (model-judged)", 3), ("cost_usd_mean", "cost/q USD", 4),
        ("retrieval_latency_s_mean", "retrieval s (mean)", 3), ("latency_s_p50", "p50 s", 2),
        ("latency_s_p95", "p95 s", 2)]


class ModelMismatch(Exception):
    pass


def answer_model(run: dict) -> str | None:
    """The answer model a run used, or None for a retrieval-only run."""
    if run.get("mode") == "retrieval-only":
        return None
    return run.get("config", {}).get("answer_model") or "unknown (not recorded)"


def check_models(runs: list[tuple[str, dict]], allow_mismatch: bool = False) -> list[str]:
    used = {name: answer_model(d) for name, d in runs if answer_model(d) is not None}
    if len(set(used.values())) <= 1:
        return []
    detail = ", ".join(f"{name}: {m}" for name, m in used.items())
    msg = f"runs use different answer models ({detail})"
    if not allow_mismatch:
        raise ModelMismatch(f"Refusing to compare: {msg}. Pass --allow-model-mismatch to compare anyway.")
    return [f"WARNING: {msg}; differences may come from the model, not retrieval."]


def judge_variant(run: dict) -> str:
    """Which judge produced a run's faithfulness score, or "-" if it has none."""
    meta = run.get("faithfulness_meta")
    if not meta:
        return "-"
    return meta.get("judge_variant") or ("claim_by_claim" if meta.get("judge_method") == "claim_by_claim"
                                         else "single_pass_no_checks")


def check_judges(runs: list[tuple[str, dict]]) -> list[str]:
    """A warning if the faithfulness columns of these runs come from different judges."""
    used = {name: (judge_variant(d), d["faithfulness_meta"].get("judge_model"))
            for name, d in runs if d.get("faithfulness_meta")}
    if len(set(used.values())) <= 1:
        return []
    detail = ", ".join(f"{name}: {v} ({m or 'model not recorded'})" for name, (v, m) in used.items())
    return [f"WARNING: runs were judged by different judges ({detail}); their faithfulness scores are not comparable."]


def check_complete(runs: list[tuple[str, dict]]) -> list[str]:
    """A warning for each run that stopped before finishing its questions."""
    return [f"WARNING: {name} is incomplete ({d.get('questions_finished', '?')} of {d.get('questions_total', '?')} "
            "questions finished); its scores cover only those." for name, d in runs if d.get("incomplete")]


def _f(v, d):
    return "n/a" if v is None else f"{v:.{d}f}"


def metrics_table(runs: list[tuple[str, dict]]) -> str:
    lines = ["| Run | n | answer model | judge | " + " | ".join(c[1] for c in COLS) + " |",
             "| --- | --- | --- | --- |" + " --- |" * len(COLS)]
    for name, d in runs:
        s = dict(d["summary"])
        if s.get("mrr@5") is None:  # runs saved before MRR existed: compute from stored results
            vals = [m for m in (mrr_at_k(r["expected_report_ids"], r["retrieved_report_ids"])
                                for r in d["results"]) if m is not None]
            s["mrr@5"] = sum(vals) / len(vals)
        model = (answer_model(d) or "retrieval-only").removeprefix("anthropic/")
        lines.append(f"| {name} | {s['n']} | {model} | {judge_variant(d)} | " + " | ".join(_f(s.get(k), p) for k, _, p in COLS) + " |")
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
    ap.add_argument("--allow-model-mismatch", action="store_true")
    a = ap.parse_args()
    runs = [(p.stem, json.loads(p.read_text(encoding="utf-8"))) for p in a.runs]
    try:
        warnings = check_models(runs, a.allow_model_mismatch) + check_judges(runs) + check_complete(runs)
    except ModelMismatch as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    for w in warnings:
        print(f"> {w}\n")
    print(metrics_table(runs))
    if a.questions:
        print()
        print(question_table(runs, a.questions.split(",")))


if __name__ == "__main__":
    main()
