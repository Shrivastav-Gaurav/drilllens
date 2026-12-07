"""Gate for the single_pass_policies judge on the 25 reviewed rows of data/REVIEW.md.

Usage:
  python -m src.eval.review_gate --estimate             # print the cost, call nothing
  python -m src.eval.review_gate [--save-as NAME]       # judge the 25 rows and apply the pass rule

Pass rule (EXPERIMENTS.md, fixed before running): at least 23 of 25 agree with the reviewer's verdict and at
most 1 false pass (judge faithful, reviewer unfaithful). Judge verdicts are model-judged. The reviewer's
verdicts are the user's own calls for q16, q22 and q58 and a second model's for the other 22. Spend is capped
by DRILLLENS_MAX_USD_PER_RUN. Exit code 1 if the gate fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.config import JUDGE_MODEL, max_usd_per_run
from src.eval.calibrate_judge import reports_by_id
from src.eval.estimate import Call, estimate, fetch_prices, print_estimate
from src.eval.import_review import parse_review
from src.eval.judge import judge_answer_single_pass, judge_call_spec
from src.eval.judge_run import rubric_id, variant_for
from src.eval.review_packet import ROWS_PATH, answer_sha, load_runs
from src.eval.run_eval import RUNS_DIR, Budget

REVIEW_PATH = ROWS_PATH.parent / "REVIEW.md"
N_ROWS, MIN_AGREE, MAX_FALSE_PASS = 25, 23, 1


def gate_rows(review_path: Path = REVIEW_PATH, rows_path: Path = ROWS_PATH) -> list[dict]:
    """Each reviewed row: the saved answer, its cited ids and the reviewer's verdict."""
    reviewer = {v["id"]: v["verdict"] for v in parse_review(review_path.read_text(encoding="utf-8-sig"))["verdicts"]}
    runs = load_runs()
    out = []
    for ref in json.loads(rows_path.read_text(encoding="utf-8"))["rows"]:
        r = next(x for x in runs[ref["run"]]["results"] if x["id"] == ref["id"])
        if answer_sha(r["answer_text"]) != ref["answer_sha"]:
            raise ValueError(f"{ref['id']}: the answer in {ref['run']} changed since the packet was built")
        out.append({"id": ref["id"], "run": ref["run"], "answer_text": r["answer_text"],
                    "cited_report_ids": r["cited_report_ids"], "reviewer": reviewer[ref["id"]]})
    return out


def gate_result(rows: list[dict]) -> dict:
    bad = [r for r in rows if r["judge"] != r["reviewer"]]
    false_passes = sum(r["judge"] == "faithful" for r in bad)
    agree = len(rows) - len(bad)
    return {"n": len(rows), "agree": agree, "false_passes": false_passes, "false_fails": len(bad) - false_passes,
            "disagreements": [r["id"] for r in bad],
            "passed": len(rows) == N_ROWS and agree >= MIN_AGREE and false_passes <= MAX_FALSE_PASS}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--save-as")
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    from src.llm import configure_cache
    cache = configure_cache(enabled=not a.no_cache)
    reports, rows = reports_by_id(), gate_rows()

    if a.estimate:
        calls = []
        for r in rows:
            system, user, schema, out_tokens = judge_call_spec("single_pass", r["answer_text"], r["cited_report_ids"],
                                                               reports)
            calls.append(Call("judge (single_pass_policies) on the 25 reviewed rows", JUDGE_MODEL, system, user, schema,
                              out_tokens))
        print_estimate(estimate(calls, fetch_prices([JUDGE_MODEL]), cache))
        return

    budget = Budget(max_usd=max_usd_per_run())
    last = 0.0
    for r in rows:
        if not budget.allows(last):
            sys.exit(budget.stop_reason(last, sum("judge" in x for x in rows), len(rows), "row"))
        j = judge_answer_single_pass(r["answer_text"], r["cited_report_ids"], reports, cache=cache)
        budget.charge(j.cost_usd)
        last = j.cost_usd
        r.update(judge=j.verdict, reason=j.reason, unsupported_claims=j.unsupported_claims, claims=j.claims,
                 cost_usd=j.cost_usd)
    g = gate_result(rows)
    print(f"{'id':5} {'reviewer':11} {'judge':11}")
    for r in rows:
        print(f"{r['id']:5} {r['reviewer']:11} {r['judge']:11}{'  <-- differs' if r['judge'] != r['reviewer'] else ''}")
    print(f"\nagreement {g['agree']}/{g['n']} (pass: at least {MIN_AGREE})   false passes {g['false_passes']} "
          f"(pass: at most {MAX_FALSE_PASS})   false fails {g['false_fails']}")
    print(f"GATE {'PASSED' if g['passed'] else 'FAILED'}")
    for r in rows:
        if r["judge"] != r["reviewer"]:
            print(f"\n{r['id']}: judge {r['judge']}, reviewer {r['reviewer']}\n  reason: {r['reason']}")
            for c in r["unsupported_claims"]:
                print(f"  claim: {c}")
    overturned = [r["id"] for r in rows if r["reason"].startswith("code checks overturned")]
    dropped = [r["id"] for r in rows if r["reason"].startswith("code dropped")]
    print(f"\ncode overturned a faithful verdict: {overturned or 'none'}   code dropped an objection: {dropped or 'none'}")
    print(f"judge {JUDGE_MODEL} (single_pass_policies)  spent ${budget.spent_usd:.4f}  cache "
          f"{cache.hits if cache else 0} hits / {cache.misses if cache else 0} misses")
    if a.save_as:
        dest = RUNS_DIR / f"{a.save_as}.json"
        dest.write_text(json.dumps({"kind": "judge-gate-review25", "judge_model": JUDGE_MODEL,
                                    "judge_variant": variant_for("single_pass"), "rubric_id": rubric_id("single_pass"),
                                    "model_judged": True, "spent_usd": budget.spent_usd, "gate": g, "rows": rows},
                                   indent=2), encoding="utf-8")
        print(f"saved {dest}")
    if not g["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
