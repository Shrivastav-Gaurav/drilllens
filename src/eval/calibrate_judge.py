"""Run the faithfulness judge on the planted-fault cases and report accuracy, false-pass and false-fail.

Usage:
  python -m src.eval.calibrate_judge --estimate      # print the cost estimate, no model call
  python -m src.eval.calibrate_judge [--save-as NAME] [--no-cache]

Spend is capped by DRILLLENS_MAX_USD_PER_RUN. The judge sees only the cited reports.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from src.config import JUDGE_MODEL, REPORTS_PATH, max_usd_per_run
from src.eval.estimate import Call, estimate, fetch_prices, print_estimate
from src.eval.judge import judge_call_spec, judge_fn, judge_method, score_calibration
from src.eval.make_calibration import FRESH_PATH, OUT_PATH, load
from src.eval.run_eval import RUNS_DIR, Budget



def reports_by_id() -> dict[str, str]:
    return {r["report_id"]: r["text"] for r in load(REPORTS_PATH)}


def calibration_calls(cases: list[dict], reports: dict[str, str], method: str | None = None) -> list[Call]:
    method = judge_method(method)
    out = []
    for c in cases:
        system, user, schema, out_tokens = judge_call_spec(method, c["answer_text"], c["cited_report_ids"], reports)
        out.append(Call(f"judge ({method}) on calibration cases", JUDGE_MODEL, system, user, schema, out_tokens))
    return out


def print_scores(s: dict) -> None:
    def f(v):
        return "n/a" if v is None else f"{v:.3f}"
    print(f"{'fault type':24} {'n':>3} {'accuracy':>9} {'false-pass':>11} {'false-fail':>11}")
    for name, r in [*s["by_fault_type"].items(), ("ALL", s["overall"])]:
        print(f"{name:24} {r['n']:>3} {f(r['accuracy']):>9} "
              f"{f(r['false_pass_rate'])} ({r['false_passes']}/{r['n_faulty']})".ljust(52)
              + f" {f(r['false_fail_rate'])} ({r['false_fails']}/{r['n_faithful']})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=Path, default=OUT_PATH)
    ap.add_argument("--estimate", action="store_true", help="print the cost estimate and stop")
    ap.add_argument("--save-as", help="write the run to src/eval/runs/<name>.json")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="use the fresh set (data/judge_calibration_fresh.jsonl)")
    ap.add_argument("--method", choices=["single_pass", "claim_by_claim"],
                    help="judge to use (default: DRILLLENS_JUDGE_METHOD, else single_pass)")
    a = ap.parse_args()
    method = judge_method(a.method)
    from src.llm import configure_cache
    cache = configure_cache(enabled=not a.no_cache)
    cases = load(FRESH_PATH if a.fresh else a.cases)
    reports = reports_by_id()

    if a.estimate:
        print_estimate(estimate(calibration_calls(cases, reports, method), fetch_prices([JUDGE_MODEL]), cache))
        return

    budget = Budget(max_usd=max_usd_per_run())
    verdicts, rows, stopped, last = {}, [], None, 0.0
    for c in cases:
        if not budget.allows(last):
            stopped = budget.stop_reason(last, len(rows), len(cases), "case")
            break
        r = judge_fn(method)(c["answer_text"], c["cited_report_ids"], reports, cache=cache)
        budget.charge(r.cost_usd)
        last = r.cost_usd
        verdicts[c["id"]] = r.verdict
        rows.append({"id": c["id"], "label": c["label"], "fault_type": c["fault_type"],
                     "control_for": c["control_for"], "verdict": r.verdict, "reason": r.reason,
                     "unsupported_claims": r.unsupported_claims, "claims": r.claims, "cost_usd": r.cost_usd})
    done = [c for c in cases if c["id"] in verdicts]
    scores = score_calibration(done, verdicts)
    print_scores(scores)
    print(f"\njudge {JUDGE_MODEL}  cases {len(done)}/{len(cases)}  spent ${budget.spent_usd:.4f}"
          f"  cache {cache.hits if cache else 0} hits / {cache.misses if cache else 0} misses")
    payload = {"timestamp": dt.datetime.now().strftime("%Y%m%d-%H%M%S"), "kind": "judge-calibration",
               "judge_model": JUDGE_MODEL, "judge_method": method, "labels": "planted faults, set by the generator (not model-labelled)",
               "budget": {"max_usd": budget.max_usd, "spent_usd": budget.spent_usd, "stopped_early": stopped},
               "scores": scores, "results": rows}
    if a.save_as:
        RUNS_DIR.mkdir(exist_ok=True)
        (RUNS_DIR / f"{a.save_as}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"saved {RUNS_DIR / (a.save_as + '.json')}")
    if stopped:
        print(f"*** STOPPED EARLY: {stopped} ***", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
