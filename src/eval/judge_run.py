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
from src.eval.calibrate_judge import reports_by_id
from src.eval.estimate import Call, estimate, fetch_prices, print_estimate
from src.eval.judge import CLAIM_SYSTEM, SINGLE_PASS_SYSTEM, judge_call_spec, judge_fn, judge_method
from src.eval.run_eval import Budget


def rubric_id(method: str = "claim_by_claim") -> str:
    return hashlib.sha256((CLAIM_SYSTEM if method == "claim_by_claim" else SINGLE_PASS_SYSTEM).encode("utf-8")).hexdigest()[:12]


def judge_meta_warnings(answer_model: str | None, judge_model: str) -> list[str]:
    """Warnings about the pairing of answer model and judge model (a model grading its own answers)."""
    if answer_model and answer_model == judge_model:
        return [f"the judge model ({judge_model}) is also the answer model; it is grading its own answers"]
    return []


def judge_calls(run: dict, reports: dict[str, str], method: str | None = None) -> list[Call]:
    method = judge_method(method)
    out = []
    for r in run["results"]:
        if r["refused"] or not r["cited_report_ids"]:
            continue
        system, user, schema, out_tokens = judge_call_spec(method, r["answer_text"], r["cited_report_ids"], reports)
        out.append(Call(f"faithfulness judge ({method}) on the run's answers", JUDGE_MODEL, system, user, schema,
                        out_tokens))
    return out


def summarize(results: list[dict]) -> dict:
    judged = [r for r in results if r.get("faithfulness", {}).get("verdict") in ("faithful", "unfaithful")]
    bad = [r["id"] for r in judged if r["faithfulness"]["verdict"] == "unfaithful"]
    return {"faithfulness": (len(judged) - len(bad)) / len(judged) if judged else None,
            "faithfulness_detail": {"n_judged": len(judged), "n_unfaithful": len(bad), "unfaithful_ids": bad,
                                    "n_no_claims": sum(r.get("faithfulness", {}).get("verdict") == "no_claims"
                                                       for r in results)}}


def variant_for(method: str) -> str:
    return "claim_by_claim" if method == "claim_by_claim" else "single_pass_screenfix"


def variant_of(meta: dict) -> str:
    """Which judge produced a run's scores. Runs saved before the code checks existed have no variant."""
    if meta.get("judge_variant"):
        return meta["judge_variant"]
    return "claim_by_claim" if meta.get("judge_method") == "claim_by_claim" else "single_pass_no_checks"


def archive_prior_scores(run: dict, new_method: str) -> bool:
    """Keep scores from a different judge method aside as `faithfulness_<method>`, so re-judging does not lose
    them. A run saved before the method was recorded counts as single_pass. True if anything moved."""
    meta = run.get("faithfulness_meta")
    prior = variant_of(meta) if meta else None
    if not meta or prior == variant_for(new_method) or f"faithfulness_{prior}" in run["summary"]:
        return False
    for r in run["results"]:
        if "faithfulness" in r:
            r[f"faithfulness_{prior}"] = r.pop("faithfulness")
    s = run["summary"]
    s[f"faithfulness_{prior}"] = {"faithfulness": s.pop("faithfulness", None),
                                  "detail": s.pop("faithfulness_detail", None)}
    run[f"faithfulness_meta_{prior}"] = {**run.pop("faithfulness_meta"), "judge_variant": prior}
    return True


def archive_single_pass(run: dict) -> bool:
    return archive_prior_scores(run, "claim_by_claim")


def judge_run(run: dict, reports: dict[str, str], budget: Budget, cache=None, judge=None,
              method: str | None = None) -> str | None:
    """Judge every result in `run` in place. Returns a stop reason if the spend cap ended it early.

    `method` defaults to DRILLLENS_JUDGE_METHOD, then single_pass."""
    method = judge_method(method)
    judge = judge or judge_fn(method)
    archive_prior_scores(run, method)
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
    run["faithfulness_meta"] = {"judge_model": JUDGE_MODEL, "rubric_id": rubric_id(method), "judge_method": method,
                                "answer_model": run.get("config", {}).get("answer_model"),
                                "judge_variant": variant_for(method),
                                "code_checks": ["numeric", "verbatim_quote", "hedge_on_answer_line", "objection_types"],
                                "model_judged": True,
                                "cost_usd": budget.spent_usd, "stopped_early": stopped,
                                "note": "model-judged, not human-reviewed; refusals (no_claims) are not scored"}
    return stopped


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--method", choices=["single_pass", "claim_by_claim"],
                    help="judge to use (default: DRILLLENS_JUDGE_METHOD, else single_pass)")
    a = ap.parse_args()
    method = judge_method(a.method)
    from src.llm import configure_cache
    cache = configure_cache(enabled=not a.no_cache)
    run = json.loads(a.run.read_text(encoding="utf-8"))
    reports = reports_by_id()
    for w in judge_meta_warnings(run.get("config", {}).get("answer_model"), JUDGE_MODEL):
        print(f"WARNING: {w}", file=sys.stderr)

    if a.estimate:
        print_estimate(estimate(judge_calls(run, reports, method), fetch_prices([JUDGE_MODEL]), cache))
        print(f"spend cap per run (DRILLLENS_MAX_USD_PER_RUN): ${max_usd_per_run():.2f}")
        return

    budget = Budget(max_usd=max_usd_per_run())
    stopped = judge_run(run, reports, budget, cache, method=method)
    for r in run["results"]:
        f = r.get("faithfulness")
        if f:
            print(f"{r['id']:4} {f['verdict']:10} ${f['cost_usd']:.4f}  {f['reason'][:110]}")
    s = run["summary"]
    d = s["faithfulness_detail"]
    print(f"\nmodel-judged faithfulness {s['faithfulness']}  ({d['n_judged'] - d['n_unfaithful']}/{d['n_judged']} answered "
          f"questions faithful; unfaithful: {d['unfaithful_ids']}; {d['n_no_claims']} refusals not scored)")
    print(f"judge {JUDGE_MODEL} ({method})  spent ${budget.spent_usd:.4f}  cache "
          f"{cache.hits if cache else 0} hits / {cache.misses if cache else 0} misses")
    a.run.write_text(json.dumps(run, indent=2), encoding="utf-8")
    print(f"wrote {a.run}")
    if stopped:
        print(f"*** STOPPED EARLY: {stopped} ***", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
