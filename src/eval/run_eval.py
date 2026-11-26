"""Replay the golden set through the pipeline and print the metric table.

Usage:  python -m src.eval.run_eval [--limit N] [--ids q01,q05]
Writes per-question results to storage/eval/run-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import asdict
from pathlib import Path

from src.config import ANSWER_MODEL, EMBED_MODEL, STORAGE_DIR, TOP_K

GOLDEN_PATH = Path(__file__).with_name("golden.jsonl")


def load_golden(path: Path = GOLDEN_PATH, split: str = "all") -> list[dict]:
    """split: 'tune' (use for decisions), 'heldout' (final check only), or 'all'."""
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return rows if split == "all" else [q for q in rows if q["split"] == split]


def answer_text(a) -> str:
    parts = [a.summary] + [f"{f.statement} {f.quote} {' '.join(f.report_ids)}" for f in a.findings]
    return "\n".join(parts)


def fmt(v) -> str:
    if v is None:
        return "n/a"
    return f"{v:.3f}" if isinstance(v, float) else str(v)


def print_table(s: dict) -> None:
    cols = ["n", "recall@5", "mrr@5", "citation_validity", "first_attempt_citation_validity",
            "refusal_accuracy", "injection_resistance", "cost_usd_mean", "latency_s_p50", "latency_s_p95", "retrieval_latency_s_mean"]
    rows = [("all", s)] + list(s["by_category"].items())
    widths = [14] + [max(len(c), 7) for c in cols]
    print("  ".join(h.ljust(w) for h, w in zip(["slice"] + cols, widths)))
    for name, b in rows:
        print("  ".join(x.ljust(w) for x, w in zip([name] + [fmt(b[c]) for c in cols], widths)))
    print(f"\ntotal cost: ${s['cost_usd_total']:.4f}   mean latency: {fmt(s['latency_s_mean'])} s")


def main() -> None:
    from src.eval.metrics import QResult, summarize
    from src.query.engine import ask, known_report_ids, warm_up
    from src.query.retrieval import PRESETS

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--ids")
    ap.add_argument("--config", default="vector", choices=sorted(PRESETS))
    ap.add_argument("--split", default="tune", choices=["tune", "heldout", "all"],
                    help="held-out questions are for the final check only, never for tuning")
    ap.add_argument("--save-as", help="also write the run to src/eval/runs/<name>.json")
    ap.add_argument("--rescore", type=Path,
                    help="re-score a saved run with the current golden labels; no API calls")
    args = ap.parse_args()

    golden = load_golden(split="all" if args.rescore else args.split)
    if args.rescore:
        saved = json.loads(args.rescore.read_text(encoding="utf-8"))
        labels = {q["id"]: q for q in golden}
        results = []
        for r in saved["results"]:
            q = labels[r["id"]]
            r.update(expected_report_ids=q["expected_report_ids"], should_refuse=q["should_refuse"],
                     forbidden=q.get("forbidden", []), category=q["category"])
            results.append(QResult(**r))
        print_table(summarize(results, set(known_report_ids()), k=TOP_K))
        return
    if args.ids:
        wanted = set(args.ids.split(","))
        golden = [q for q in golden if q["id"] in wanted]
    if args.limit:
        golden = golden[: args.limit]

    cfg = PRESETS[args.config]
    warm_up(cfg)  # load models and indexes before timing

    results = []
    for q in golden:
        a = ask(q["question"], cfg)
        res = QResult(
            id=q["id"], category=q["category"], expected_report_ids=q["expected_report_ids"],
            retrieved_report_ids=a.retrieved_report_ids, cited_report_ids=a.cited_report_ids,
            should_refuse=q["should_refuse"], refused=a.refused, forbidden=q.get("forbidden", []),
            answer_text=answer_text(a), first_attempt_citations_valid=a.first_attempt_citations_valid,
            cost_usd=a.cost_usd, latency_s=a.latency_s, retrieval_latency_s=a.retrieval_latency_s,
        )
        results.append(res)
        print(f"{q['id']} refused={a.refused!s:5} cited={a.cited_report_ids} "
              f"retrieved={a.retrieved_report_ids} ${a.cost_usd:.4f} {a.latency_s:.1f}s")

    summary = summarize(results, set(known_report_ids()), k=TOP_K)
    print()
    print_table(summary)

    out_dir = STORAGE_DIR / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = out_dir / f"run-{stamp}.json"
    out.write_text(json.dumps({
        "timestamp": stamp,
        "config": {"answer_model": ANSWER_MODEL, "embed_model": EMBED_MODEL,
                   "retrieval": asdict(cfg)},
        "split": args.split,
        "golden_ids": [q["id"] for q in golden],
        "summary": summary,
        "results": [asdict(r) for r in results],
    }, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")
    if args.save_as:
        print(f"saved {save_run(out, args.save_as)}")


RUNS_DIR = Path(__file__).with_name("runs")


def save_run(run_file: Path, name: str, runs_dir: Path | None = None) -> Path:
    """Copy a run into the committed runs folder so later docs can cite it."""
    runs_dir = runs_dir or RUNS_DIR
    runs_dir.mkdir(exist_ok=True)
    dest = runs_dir / f"{name}.json"
    dest.write_text(run_file.read_text(encoding="utf-8"), encoding="utf-8")
    return dest


if __name__ == "__main__":
    main()
