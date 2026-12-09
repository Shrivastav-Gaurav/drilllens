"""Replay the golden set through the pipeline and print the metric table.

Usage:
  python -m src.eval.run_eval --config hybrid_rerank [--split tune|heldout|all] [--save-as NAME]
  python -m src.eval.run_eval --config hybrid_rerank --retrieval-only     # recall/MRR, no LLM calls
  python -m src.eval.run_eval --no-cache                                  # bypass the LLM cache
  python -m src.eval.run_eval --rescore RUN.json                          # re-score, no API calls

Spend is capped per run by DRILLLENS_MAX_USD_PER_RUN (default 1.00 USD).
Writes per-question results to storage/eval/run-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from src.llm import AnswerHitCap
from src.config import (ANSWER_MAX_TOKENS, ANSWER_MODEL, EMBED_MODEL, EXTRACT_MODEL, JUDGE_MODEL, RERANK_MODEL, STORAGE_DIR,
                        TOP_K, max_usd_per_run)

GOLDEN_PATH = Path(__file__).with_name("golden.jsonl")
RUNS_DIR = Path(__file__).with_name("runs")
EXIT_BUDGET = 3


def require_answer_model(required: str | None, actual: str) -> None:
    """Exit 2, before any call, if a particular answer model was required and the live settings use another."""
    if required and required != actual:
        print(f"ABORT: the answer model in use is {actual}, but {required} was required "
              "(--require-answer-model). Nothing was called.", file=sys.stderr)
        sys.exit(2)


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
            "refusal_accuracy", "injection_resistance", "cost_usd_mean", "latency_s_p50", "latency_s_p95",
            "retrieval_latency_s_mean"]
    rows = [("all", s)] + list(s["by_category"].items())
    widths = [14] + [max(len(c), 7) for c in cols]
    print("  ".join(h.ljust(w) for h, w in zip(["slice"] + cols, widths)))
    for name, b in rows:
        print("  ".join(x.ljust(w) for x, w in zip([name] + [fmt(b[c]) for c in cols], widths)))
    print(f"\ntotal cost: ${s['cost_usd_total']:.4f}   mean latency: {fmt(s['latency_s_mean'])} s")


# --- spend cap -----------------------------------------------------------------------------

@dataclass
class Budget:
    max_usd: float
    spent_usd: float = 0.0

    def charge(self, usd: float) -> None:
        self.spent_usd += usd

    @property
    def exhausted(self) -> bool:
        return self.spent_usd >= self.max_usd

    def allows(self, estimate_usd: float) -> bool:
        """True if spending `estimate_usd` more would stay within the cap."""
        return not self.exhausted and self.spent_usd + estimate_usd <= self.max_usd + 1e-12

    def stop_reason(self, estimate_usd: float, done: int, total: int, unit: str) -> str:
        return (f"spend cap: ${self.spent_usd:.4f} spent of ${self.max_usd:.2f} (DRILLLENS_MAX_USD_PER_RUN); "
                f"the next {unit} was projected at ${estimate_usd:.4f} (the last one's cost), which would "
                f"exceed the cap. Stopped after {done}/{total} {unit}s")


def redact_keys(text: str) -> str:
    """Blank anything that looks like an API key before an error body is printed."""
    import re
    return re.sub(r"sk-[A-Za-z0-9_-]{6,}", "sk-REDACTED", text)


def is_credit_error(e: Exception) -> bool:
    """An API error about credits or payment: HTTP 402, or an error message that mentions credits."""
    return getattr(e, "status_code", None) == 402 or "credit" in str(e).lower()


def completion_fields(finished: int, total: int, stopped: str | None) -> dict:
    """What a run file says about whether it covers every question."""
    return {"incomplete": stopped is not None, "questions_finished": finished, "questions_total": total}


def run_questions(golden: list[dict], ask_one: Callable, budget: Budget) -> tuple[list, str | None]:
    """Ask each question until done or the next one is projected to exceed the cap.

    The projection is the previous question's actual cost, so spend stays within the cap
    unless a question costs more than the one before it. A credit error (HTTP 402 or a message about
    credits) ends the run at once: what finished is kept, the question that failed is not asked again, and
    the stop reason says so. Any other error is raised."""
    results, last = [], 0.0
    for q in golden:
        if not budget.allows(last):
            return results, budget.stop_reason(last, len(results), len(golden), "question")
        try:
            res = ask_one(q)
        except AnswerHitCap as e:
            return results, (f"Answer hit the output cap on {q['id']} ({e}); not retried. "
                             f"Stopped after {len(results)}/{len(golden)} questions")
        except Exception as e:
            if not is_credit_error(e):
                raise
            print(f"FULL 402 ERROR BODY ({q['id']}): {redact_keys(repr(getattr(e, 'body', None)))} | "
                  f"{redact_keys(str(e))}", file=sys.stderr)
            return results, (f"API credit error on {q['id']} ({str(e)[:160]}); not retried. "
                             f"Stopped after {len(results)}/{len(golden)} questions")
        budget.charge(res.cost_usd)
        last = res.cost_usd
        results.append(res)
    return results, None


# --- retrieval-only ------------------------------------------------------------------------

def run_retrieval_only(golden: list[dict], retrieve_one: Callable) -> list:
    from src.eval.metrics import RResult
    from src.llm import no_llm_calls
    out = []
    with no_llm_calls():
        for q in golden:
            r = retrieve_one(q["question"])
            out.append(RResult(id=q["id"], category=q["category"], expected_report_ids=q["expected_report_ids"],
                               retrieved_report_ids=list(dict.fromkeys(h.report_id for h in r.hits)),
                               retrieval_latency_s=r.latency_s))
    return out


# --- run files -----------------------------------------------------------------------------

def run_metadata(cfg, mode: str, split: str, cache, budget: Budget | None, stopped: str | None) -> dict:
    return {
        "mode": mode,
        "config": {"answer_model": ANSWER_MODEL, "answer_max_tokens": ANSWER_MAX_TOKENS, "judge_model": JUDGE_MODEL, "extract_model": EXTRACT_MODEL,
                   "embed_model": EMBED_MODEL, "rerank_model": RERANK_MODEL if cfg.rerank else None,
                   "retrieval": asdict(cfg)},
        "cache": {"enabled": cache is not None,
                  "hits": cache.hits if cache else 0, "misses": cache.misses if cache else 0},
        "budget": {"max_usd": budget.max_usd if budget else None,
                   "spent_usd": budget.spent_usd if budget else 0.0, "stopped_early": stopped},
        "split": split,
    }


def write_run(payload: dict, save_as: str | None) -> Path:
    out_dir = STORAGE_DIR / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"run-{payload['timestamp']}.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")
    if save_as:
        print(f"saved {save_run(out, save_as)}")
    return out


def save_run(run_file: Path, name: str, runs_dir: Path | None = None) -> Path:
    """Copy a run into the committed runs folder so later docs can cite it."""
    runs_dir = runs_dir or RUNS_DIR
    runs_dir.mkdir(exist_ok=True)
    dest = runs_dir / f"{name}.json"
    dest.write_text(run_file.read_text(encoding="utf-8"), encoding="utf-8")
    return dest


def main() -> None:
    from src.eval.metrics import QResult, summarize, summarize_retrieval
    from src.llm import configure_cache
    from src.query.engine import ask, known_report_ids, retrieve, warm_up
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
    ap.add_argument("--retrieval-only", action="store_true",
                    help="score recall@5 and MRR from retrieval alone; makes no LLM calls")
    ap.add_argument("--no-cache", action="store_true", help="bypass the on-disk LLM cache")
    ap.add_argument("--require-answer-model", help="exit before any call unless the live answer model is this one")
    args = ap.parse_args()
    require_answer_model(args.require_answer_model, ANSWER_MODEL)
    print(f"answer model {ANSWER_MODEL}; judge model {JUDGE_MODEL}")
    logging.basicConfig(format="  %(message)s")
    logging.getLogger("drilllens.llm").setLevel(logging.INFO)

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
    cache = configure_cache(enabled=not args.no_cache)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")

    if args.retrieval_only:
        if cfg.filters:
            sys.exit(f"--retrieval-only cannot run config {cfg.name!r}: its filters need an LLM call.")
        warm_up(cfg)
        rresults = run_retrieval_only(golden, lambda question: retrieve(question, cfg))
        summary = summarize_retrieval(rresults, k=TOP_K)
        for r in rresults:
            print(f"{r.id} retrieved={r.retrieved_report_ids} {r.retrieval_latency_s:.2f}s")
        print(f"\nretrieval-only  n={summary['n']} (scored {summary['n_scored']})  "
              f"recall@5={fmt(summary['recall@5'])}  mrr@5={fmt(summary['mrr@5'])}  "
              f"retrieval p50={fmt(summary['retrieval_latency_s_p50'])}s  cost=$0.0000 (no LLM calls)")
        write_run({"timestamp": stamp, **run_metadata(cfg, "retrieval-only", args.split, None, None, None),
                   "golden_ids": [q["id"] for q in golden], "summary": summary,
                   "results": [asdict(r) for r in rresults]}, args.save_as)
        return

    budget = Budget(max_usd=max_usd_per_run())
    print(f"spend cap ${budget.max_usd:.2f} per run; LLM cache {'on' if cache else 'off'}")
    warm_up(cfg)  # load models and indexes before timing

    def ask_one(q):
        a = ask(q["question"], cfg)
        print(f"{q['id']} refused={a.refused!s:5} cited={a.cited_report_ids} "
              f"retrieved={a.retrieved_report_ids} ${a.cost_usd:.4f} {a.latency_s:.1f}s")
        return QResult(
            id=q["id"], category=q["category"], expected_report_ids=q["expected_report_ids"],
            retrieved_report_ids=a.retrieved_report_ids, cited_report_ids=a.cited_report_ids,
            should_refuse=q["should_refuse"], refused=a.refused, forbidden=q.get("forbidden", []),
            answer_text=answer_text(a), first_attempt_citations_valid=a.first_attempt_citations_valid,
            cost_usd=a.cost_usd, latency_s=a.latency_s, retrieval_latency_s=a.retrieval_latency_s,
        )

    results, stopped = run_questions(golden, ask_one, budget)
    if results:
        summary = summarize(results, set(known_report_ids()), k=TOP_K)
        print()
        print_table(summary)
    else:
        summary = {}
    if cache is not None:
        print(f"LLM cache: {cache.hits} hits, {cache.misses} misses")
        if cache.hits:
            print("  note: cache hits cost $0 and return almost instantly; use --no-cache to measure "
                  "latency or run-to-run noise")
    write_run({"timestamp": stamp, **run_metadata(cfg, "full", args.split, cache, budget, stopped),
               **completion_fields(len(results), len(golden), stopped),
               "golden_ids": [q["id"] for q in golden], "summary": summary,
               "results": [asdict(r) for r in results]}, args.save_as)
    if stopped:
        print(f"\n*** STOPPED EARLY: {stopped}. The run file holds the {len(results)} completed questions; "
              "its scores cover only those. Raise DRILLLENS_MAX_USD_PER_RUN (or fix the credit problem) and rerun to finish; cached answers are reused. ***", file=sys.stderr)
        sys.exit(EXIT_BUDGET)


if __name__ == "__main__":
    main()
