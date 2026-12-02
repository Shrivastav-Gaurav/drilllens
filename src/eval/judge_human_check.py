"""Run the judge on the rows of data/judge_review.csv that a person has labelled, and compare.

Usage:
  python -m src.eval.judge_human_check --estimate      # print the cost, call nothing
  python -m src.eval.judge_human_check [--save-as NAME]

Only rows with a my_label are used ("human-reviewed"). The judge's new verdict is compared with that
label, next to the earlier single-pass judge verdict and the Opus label stored in the CSV. Spend is capped
by DRILLLENS_MAX_USD_PER_RUN.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from src.config import JUDGE_MODEL, max_usd_per_run
from src.eval.calibrate_judge import reports_by_id
from src.eval.estimate import Call, estimate, fetch_prices, print_estimate
from src.eval.judge import CLAIM_SYSTEM, judge_call_spec, judge_fn, judge_method
from src.eval.judge_review import CSV_PATH, EXTRA_ID, HELDOUT_RUN, VECTOR_RUN
from src.eval.run_eval import RUNS_DIR, Budget


def human_rows(csv_path: Path = CSV_PATH) -> list[dict]:
    """CSV rows with a my_label, each joined to the saved answer's cited report ids."""
    held = {r["id"]: r for r in json.loads(HELDOUT_RUN.read_text(encoding="utf-8"))["results"]}
    vec = {r["id"]: r for r in json.loads(VECTOR_RUN.read_text(encoding="utf-8"))["results"]}
    out = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if not row["my_label"].strip():
                continue
            src = vec["q46"] if row["id"] == EXTRA_ID else held[row["id"]]
            out.append({"id": row["id"], "my_label": row["my_label"], "old_judge": row["judge_verdict"],
                        "opus": row["opus_label"], "answer": src["answer_text"],
                        "cited": src["cited_report_ids"], "refused": src["refused"]})
    return out


def agreement(rows: list[dict], key: str) -> tuple[int, int]:
    return sum(r[key] == r["my_label"] for r in rows), len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--save-as")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--method", choices=["single_pass", "claim_by_claim"],
                    help="judge to use (default: DRILLLENS_JUDGE_METHOD, else single_pass)")
    a = ap.parse_args()
    method = judge_method(a.method)
    from src.llm import configure_cache
    cache = configure_cache(enabled=not a.no_cache)
    reports, rows = reports_by_id(), human_rows()

    if a.estimate:
        calls = []
        for r in rows:
            system, user, schema, out_tokens = judge_call_spec(method, r["answer"], r["cited"], reports)
            calls.append(Call(f"judge ({method}) on the human-reviewed rows", JUDGE_MODEL, system, user, schema,
                              out_tokens))
        print_estimate(estimate(calls, fetch_prices([JUDGE_MODEL]), cache))
        return

    budget = Budget(max_usd=max_usd_per_run())
    for r in rows:
        j = judge_fn(method)(r["answer"], r["cited"], reports, refused=r["refused"], cache=cache)
        budget.charge(j.cost_usd)
        r.update(new_judge=j.verdict, reason=j.reason, claims=j.claims, cost_usd=j.cost_usd)
        if budget.exhausted:
            sys.exit(f"spend cap reached after {r['id']}")
    print(f"{'id':18} {'my_label':11} {'new judge':11} {'old judge':11} {'opus':11}")
    for r in rows:
        print(f"{r['id']:18} {r['my_label']:11} {r['new_judge']:11} {r['old_judge']:11} {r['opus']:11}")
    for name, key in (("new judge vs me", "new_judge"), ("old single-pass judge vs me", "old_judge"),
                      ("Opus vs me", "opus")):
        ok, n = agreement(rows, key)
        print(f"{name}: {ok}/{n}")
    print(f"judge {JUDGE_MODEL}  spent ${budget.spent_usd:.4f}")
    if a.save_as:
        RUNS_DIR.mkdir(exist_ok=True)
        dest = RUNS_DIR / f"{a.save_as}.json"
        dest.write_text(json.dumps({"judge_model": JUDGE_MODEL, "judge_method": method,
                                    "system_prompt_sha": __import__("hashlib").sha256(CLAIM_SYSTEM.encode()).hexdigest()[:12],
                                    "spent_usd": budget.spent_usd, "rows": rows}, indent=2), encoding="utf-8")
        print(f"saved {dest}")


if __name__ == "__main__":
    main()
