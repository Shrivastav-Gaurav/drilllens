"""Add model-judged faithfulness to a saved eval run file.

Usage:
  python -m src.eval.judge_run RUN.json --estimate     # print the cost estimate, call nothing
  python -m src.eval.judge_run RUN.json                # judge each answer, write the scores into RUN.json

Each result gets a `faithfulness` entry; the run summary gets `faithfulness` (the share of answered
questions judged faithful) plus `faithfulness_detail`. Refusals make no claims, so code marks them
`no_claims` and they are left out of the score. Every number is model-judged: a judge-model verdict,
not a person's label. Spend is capped by DRILLLENS_MAX_USD_PER_RUN.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from src.config import JUDGE_MODEL, max_usd_per_run
from src.eval.calibrate_judge import JUDGE_OUT_TOKENS, reports_by_id
from src.eval.estimate import Call, estimate, fetch_prices, print_estimate
from src.eval.judge import CLAIM_SYSTEM, ClaimJudgeOutput, judge_answer, judge_prompt
from src.eval.run_eval import Budget


def rubric_id() -> str:
    return hashlib.sha256(CLAIM_SYSTEM.encode("utf-8")).hexdigest()[:12]


def judge_calls(run: dict, reports: dict[str, str]) -> list[Call]:
    out = []
    for r in run["results"]:
        if r["refused"] or not r["cited_report_ids"]:
            continue
        system, user = judge_prompt(r["answer_text"], r["cited_report_ids"], reports)
        out.append(Call("faithfulness judge on the run's answers", JUDGE_MODEL, system, user, ClaimJudgeOutput,
                        JUDGE_OUT_TOKENS))
    return out


def summarize(results: list[dict]) -> dict:
    judged = [r for r in results if r.get("faithfulness", {}).get("verdict") in ("faithful", "unfaithful")]
    bad = [r["id"] for r in judged if r["faithfulness"]["verdict"] == "unfaithful"]
    return {"faithfulness": (len(judged) - len(bad)) / len(judged) if judged else None,
            "faithfulness_detail": {"n_judged": len(judged), "n_unfaithful": len(bad), "unfaithful_ids": bad,
                                    "n_no_claims": sum(r.get("faithfulness", {}).get("verdict") == "no_claims"
                                                       for r in results)}}


def archive_single_pass(run: dict) -> bool:
    """Move scores from the earlier single-pass judge aside, so re-judging keeps them. True if anything moved."""
    meta = run.get("faithfulness_meta")
    if not meta or meta.get("judge_method") == "claim_by_claim" or "faithfulness_single_pass" in run["summary"]:
        return False
    for r in run["results"]:
        if "faithfulness" in r:
            r["faithfulness_single_pass"] = r.pop("faithfulness")
    s = run["summary"]
    s["faithfulness_single_pass"] = {"faithfulness": s.pop("faithfulness", None),
                                     "detail": s.pop("faithfulness_detail", None)}
    run["faithfulness_meta_single_pass"] = {**run.pop("faithfulness_meta"), "judge_method": "single_pass"}
    return True


def judge_run(run: dict, reports: dict[str, str], budget: Budget, cache=None, judge=judge_answer) -> str | None:
    """Judge every result in `run` in place. Returns a stop reason if the spend cap ended it early."""
    archive_single_pass(run)
    stopped, last, done = None, 0.0, 0
    for r in run["results"]:
        if not budget.allows(last):
            stopped = budget.stop_reason(last, done, len(run["results"]), "answer")
            break
        j = judge(r["answer_text"], r["cited_report_ids"], reports, refused=r["refused"], cache=cache)
        budget.charge(j.cost_usd)
        last = j.cost_usd
        done += 1
        r["faithfulness"] = {"verdict": j.verdict, "reason": j.reason, "unsupported_claims": j.unsupported_claims,
                             "claims": j.claims, "cost_usd": j.cost_usd, "model_judged": True}
    judged_ids = [r for r in run["results"] if "faithfulness" in r]
    run["summary"].update(summarize(judged_ids))
    run["faithfulness_meta"] = {"judge_model": JUDGE_MODEL, "rubric_id": rubric_id(), "judge_method": "claim_by_claim",
                                "model_judged": True,
                                "cost_usd": budget.spent_usd, "stopped_early": stopped,
                                "note": "model-judged, not human-reviewed; refusals (no_claims) are not scored"}
    return stopped


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args()
    from src.llm import configure_cache
    cache = configure_cache(enabled=not a.no_cache)
    run = json.loads(a.run.read_text(encoding="utf-8"))
    reports = reports_by_id()

    if a.estimate:
        print_estimate(estimate(judge_calls(run, reports), fetch_prices([JUDGE_MODEL]), cache))
        print(f"spend cap per run (DRILLLENS_MAX_USD_PER_RUN): ${max_usd_per_run():.2f}")
        return

    budget = Budget(max_usd=max_usd_per_run())
    stopped = judge_run(run, reports, budget, cache)
    for r in run["results"]:
        f = r.get("faithfulness")
        if f:
            print(f"{r['id']:4} {f['verdict']:10} ${f['cost_usd']:.4f}  {f['reason'][:110]}")
    s = run["summary"]
    d = s["faithfulness_detail"]
    print(f"\nmodel-judged faithfulness {s['faithfulness']}  ({d['n_judged'] - d['n_unfaithful']}/{d['n_judged']} answered "
          f"questions faithful; unfaithful: {d['unfaithful_ids']}; {d['n_no_claims']} refusals not scored)")
    print(f"judge {JUDGE_MODEL}  spent ${budget.spent_usd:.4f}  cache "
          f"{cache.hits if cache else 0} hits / {cache.misses if cache else 0} misses")
    a.run.write_text(json.dumps(run, indent=2), encoding="utf-8")
    print(f"wrote {a.run}")
    if stopped:
        print(f"*** STOPPED EARLY: {stopped} ***", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
