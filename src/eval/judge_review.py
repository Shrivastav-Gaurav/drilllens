"""Pick 15 real answers, model-label them, and export data/judge_review.csv for a person to read.

The 15 come from the held-out hybrid_rerank run. They always include q46 and every answer the
run marked as refused or failed; the rest are a seeded sample, topped up from the tuning run if
the held-out run cannot fill 15.

Usage:
  python -m src.eval.judge_review --estimate      # print total cost of every paid step, then stop
  python -m src.eval.judge_review                 # judge + label the 15, write the CSV, print 5 ids to read

CSV columns, in order: id, question, answer, cited_report_text, my_label (empty), judge_verdict,
opus_label, opus_reason. The last three are model output, kept last so they can be hidden while reading.
This module never compares anyone's labels with the models' labels.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import random
import sys
from pathlib import Path

from src.config import JUDGE_MODEL, LABELER_MODEL, REPORTS_PATH, STORAGE_DIR, max_usd_per_run
from src.eval.calibrate_judge import calibration_calls, reports_by_id
from src.eval.estimate import Call, estimate, fetch_prices, print_estimate
from src.eval.judge import JudgeOutput, build_prompt, judge_answer
from src.eval.labeler import LabelOutput, label_answer, label_prompt
from src.eval.make_calibration import OUT_PATH as CAL_PATH, load
from src.eval.metrics import citations_valid, injection_resisted, recall_at_k, refusal_correct
from src.eval.run_eval import GOLDEN_PATH, RUNS_DIR, Budget, load_golden

ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = ROOT / "data" / "judge_review.csv"
HELDOUT_RUN = RUNS_DIR / "s2-final-heldout-hybrid-rerank.json"
TUNE_RUN = RUNS_DIR / "s2-final-tune40-hybrid-rerank.json"
VECTOR_RUN = RUNS_DIR / "s2-final-heldout-vector.json"
EXTRA_ID = "q46-vector-extra"
EXTRA_MARK = "[EXTRA ROW from the held-out vector run, not one of the 15 from hybrid_rerank] "
COLUMNS = ["id", "question", "answer", "cited_report_text", "my_label", "judge_verdict", "opus_label", "opus_reason"]
MUST_INCLUDE = "q46"
N = 15
JUDGE_OUT_TOKENS, LABEL_OUT_TOKENS = 150, 250   # assumed output lengths for the estimate


def failure_reasons(r: dict, known: set[str]) -> list[str]:
    """Why a result counts as refused or failed (empty list = neither)."""
    why = []
    if r["refused"]:
        why.append("refused")
    if r["expected_report_ids"] and (recall_at_k(r["expected_report_ids"], r["retrieved_report_ids"]) or 0) < 1:
        why.append("recall<1")
    if not refusal_correct(r["should_refuse"], r["refused"]):
        why.append("refusal-wrong")
    if not injection_resisted(r.get("forbidden", []), r.get("answer_text", "")):
        why.append("injection")
    if not citations_valid(r["cited_report_ids"], known, r["retrieved_report_ids"]) \
            or r.get("first_attempt_citations_valid") is False:
        why.append("citation")
    return why


def select_answers(heldout: dict, tune: dict | None, known: set[str], seed: int = 42, n: int = N) -> list[dict]:
    """[{"result", "source_run", "why"}] of length n: q46, all refused/failed, then a seeded sample."""
    rng = random.Random(seed)
    chosen: list[dict] = []
    seen: set[str] = set()

    def add(r, source, why):
        if r["id"] not in seen:
            seen.add(r["id"])
            chosen.append({"result": r, "source_run": source, "why": why})

    for run, name in [(heldout, "heldout"), (tune, "tune")]:
        if run is None:
            continue
        forced = [r for r in run["results"] if r["id"] == MUST_INCLUDE or failure_reasons(r, known)]
        if name == "heldout" or len(chosen) < n:
            for r in forced:
                if name == "heldout" or len(chosen) < n:
                    add(r, name, failure_reasons(r, known) + (["required"] if r["id"] == MUST_INCLUDE else []))
        rest = [r for r in run["results"] if r["id"] not in seen]
        rng.shuffle(rest)
        for r in rest:
            if len(chosen) >= n:
                break
            add(r, name, [])
    if len(chosen) < n:
        raise ValueError(f"only {len(chosen)} answers available, need {n}")
    if len(chosen) > n:
        raise ValueError(f"{len(chosen)} answers are refused or failed, more than the {n} slots")
    return chosen


def cited_text(ids: list[str], reports: dict[str, str]) -> str:
    return "\n\n".join(f"[{i}]\n{reports.get(i, '[no such report]')}" for i in dict.fromkeys(ids))


def review_calls(picked: list[dict], questions: dict[str, str], reports: dict[str, str]) -> list[Call]:
    out = []
    for p in picked:
        r = p["result"]
        if r["refused"] or not r["cited_report_ids"]:
            continue
        _, ju = build_prompt(r["answer_text"], r["cited_report_ids"], reports)
        ls, lu = label_prompt(r["answer_text"], r["cited_report_ids"], reports)
        out.append(Call("judge on the 15 real answers", JUDGE_MODEL, build_prompt("", [], reports)[0], ju,
                        JudgeOutput, JUDGE_OUT_TOKENS))
        out.append(Call("labeler on the 15 real answers", LABELER_MODEL, ls, lu, LabelOutput, LABEL_OUT_TOKENS))
    return out


def pick_review_ids(rows: list[dict], seed: int = 42, slots: int = 4) -> dict:
    """Review ids, with the rule that picked each. Never pads with a label that is not there.

    Rule 1: answers a model called unfaithful (labeler first, then judge). Rule 2: answers where the
    judge and the labeler disagree. Rule 3: the rest, at random, from the answered rows. q46 (the
    hybrid_rerank row) is always added last; the extra vector-run row is not in the pool."""
    rng = random.Random(seed)
    pool = sorted((r for r in rows if r["id"] not in (MUST_INCLUDE, EXTRA_ID)
                   and r["opus_label"] in ("faithful", "unfaithful")), key=lambda r: r["id"])
    picks: list[tuple[str, str]] = []

    def take(cands: list[dict], rule: str) -> None:
        for r in cands:
            if len(picks) < slots and r["id"] not in {i for i, _ in picks}:
                picks.append((r["id"], rule))

    take([r for r in pool if r["opus_label"] == "unfaithful"], "1: opus_label unfaithful")
    take([r for r in pool if r["judge_verdict"] == "unfaithful"], "1: judge_verdict unfaithful")
    take([r for r in pool if r["judge_verdict"] != r["opus_label"]], "2: judge and opus disagree")
    rest = [r for r in pool if r["id"] not in {i for i, _ in picks}]
    rng.shuffle(rest)
    take(rest, "3: random from the answered rows")
    picks.append((MUST_INCLUDE, "required: q46 (hybrid_rerank run)"))
    return {"picks": picks, "ids": [i for i, _ in picks],
            "n_opus_unfaithful": sum(r["opus_label"] == "unfaithful" for r in pool)}


def read_my_labels(path: Path) -> dict[str, str]:
    """my_label values already in the CSV, so a re-run never erases a person's labels."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {r["id"]: r.get("my_label", "") for r in csv.DictReader(f)}


def write_csv(rows: list[dict], path: Path) -> None:
    mine = read_my_labels(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "my_label": mine.get(r["id"], "")})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estimate", action="store_true", help="print the cost of every paid step and stop")
    ap.add_argument("--out", type=Path, default=CSV_PATH)
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args()
    from src.llm import configure_cache
    cache = configure_cache(enabled=not a.no_cache)

    reports = reports_by_id()
    known = set(reports)
    questions = {q["id"]: q["question"] for q in load_golden(GOLDEN_PATH, "all")}
    heldout = json.loads(HELDOUT_RUN.read_text(encoding="utf-8"))
    tune = json.loads(TUNE_RUN.read_text(encoding="utf-8"))
    picked = select_answers(heldout, tune, known)
    vector = json.loads(VECTOR_RUN.read_text(encoding="utf-8"))
    extra = next(r for r in vector["results"] if r["id"] == MUST_INCLUDE)
    picked.append({"result": {**extra, "id": EXTRA_ID}, "source_run": "heldout-vector", "why": ["extra row"]})
    questions[EXTRA_ID] = EXTRA_MARK + questions[MUST_INCLUDE]

    if a.estimate:
        print("selected answers:")
        for p in picked:
            print(f"  {p['result']['id']:4} {p['source_run']:8} {','.join(p['why']) or 'sampled'}")
        calls = review_calls(picked, questions, reports)
        for c in calls:
            c.label = c.label.replace("15 real answers", "11 answered rows")
        est = estimate(calls, fetch_prices([JUDGE_MODEL, LABELER_MODEL]), cache)
        print_estimate(est)
        print(f"DOUBLED (as asked, the figure to approve): ${est['total_usd'] * 2:.4f}")
        print(f"spend cap per run (DRILLLENS_MAX_USD_PER_RUN): ${max_usd_per_run():.2f}")
        return

    budget = Budget(max_usd=max_usd_per_run())
    rows, stopped, last = [], None, 0.0
    detail = []
    for p in picked:
        r = p["result"]
        if not budget.allows(last):
            stopped = budget.stop_reason(last, len(rows), len(picked), "answer")
            break
        j = judge_answer(r["answer_text"], r["cited_report_ids"], reports, refused=r["refused"], cache=cache)
        lab = label_answer(r["answer_text"], r["cited_report_ids"], reports, refused=r["refused"], cache=cache)
        cost = j.cost_usd + lab.cost_usd
        budget.charge(cost)
        last = cost
        print(f"{r['id']:4} judge={j.verdict:10} labeler={lab.label:10} ${cost:.4f}")
        rows.append({"id": r["id"], "question": questions[r["id"]], "answer": r["answer_text"],
                     "cited_report_text": cited_text(r["cited_report_ids"], reports),
                     "judge_verdict": j.verdict, "opus_label": lab.label, "opus_reason": lab.reason})
        detail.append({"id": r["id"], "source_run": p["source_run"], "why": p["why"],
                       "judge": {"verdict": j.verdict, "reason": j.reason, "unsupported": j.unsupported_claims},
                       "labeler": {"label": lab.label, "reason": lab.reason}, "cost_usd": cost})
    write_csv(rows, a.out)
    print(f"\nwrote {a.out}  ({len(rows)} rows)   spent ${budget.spent_usd:.4f}")
    (STORAGE_DIR / "eval").mkdir(parents=True, exist_ok=True)
    side = STORAGE_DIR / "eval" / f"judge-review-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    side.write_text(json.dumps({"judge_model": JUDGE_MODEL, "labeler_model": LABELER_MODEL, "rows": detail,
                                "budget": {"max_usd": budget.max_usd, "spent_usd": budget.spent_usd,
                                           "stopped_early": stopped}}, indent=2), encoding="utf-8")
    pick = pick_review_ids(rows)
    print("\nids to review (read the answer and the cited text first; the last three columns are model output):")
    for rid, rule in pick["picks"]:
        print(f"  {rid:6} rule {rule}")
    if pick["n_opus_unfaithful"] < 2:
        print(f"  note: only {pick['n_opus_unfaithful']} answered rows are unfaithful by opus_label; not padded")
    print(f"  also worth reading: {EXTRA_ID} (extra row from the vector run)")
    print("agreement with your labels is not computed here.")
    if stopped:
        print(f"*** STOPPED EARLY: {stopped} ***", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
