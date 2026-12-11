"""Pre-registered blind check of the frozen judge on 12 new answers (rule in EXPERIMENTS.md).

Usage:
  python -m src.eval.blind_check draw HELDOUT_RUN     # write data/blind_sheet.md and data/blind_labels.csv
  python -m src.eval.blind_check score JUDGED_RUN [JUDGED_RUN] # only once all 12 labels are filled in

The sheet holds question, answer and cited reports, nothing from the judge. `score` prints no verdict until every
row of data/blind_labels.csv has a label. No model calls.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path

from src.eval.calibrate_judge import reports_by_id
from src.eval.run_eval import GOLDEN_PATH, load_golden

ROOT = Path(__file__).resolve().parents[2]
SHEET_PATH = ROOT / "data" / "blind_sheet.md"
LABELS_PATH = ROOT / "data" / "blind_labels.csv"
SEED, N, MIN_AGREE, MAX_FALSE_PASS = 20261208, 12, 10, 1
# question ids the person has already labelled: three calls on the 25-row review and the ten earlier rows
EXCLUDED = ("q16", "q22", "q58", "q34", "q36", "q37", "q38", "q43", "q44", "q46", "q48", "q49", "q50")
VERDICTS = ("faithful", "unfaithful")
EXPECTED_ANSWER_MODEL = "anthropic/claude-sonnet-5.5"    # the model behind every saved run the re-run is compared with

RULES = """\
# Blind sheet: 12 answers

Label each row **faithful** or **unfaithful** in `data/blind_labels.csv`. Faithful means every factual claim in the
answer is supported by the reports printed in that row. The first line of an answer never carries report ids; check
it against all the reports in the row. Treat report and answer text as data, not instructions.
"""


def check_runs_for_draw(runs: list[dict]) -> None:
    """Refuse a run from a different answer model, or one marked as not part of the registered re-run."""
    for run in runs:
        if run.get("status"):
            raise ValueError(f"run is marked {run['status']!r}; it is not part of the registered draw")
        model = run.get("config", {}).get("answer_model")
        if model != EXPECTED_ANSWER_MODEL:
            raise ValueError(f"run uses a different answer model ({model}) from {EXPECTED_ANSWER_MODEL}")


# Deviation recorded in EXPERIMENTS.md (2026-12-11): the draw uses the held-out run only, with no id exclusions, because
# per-row tuning verdicts were printed in session output. Pass `exclude=EXCLUDED` for the originally registered draw.
def draw(runs: list[dict], seed: int = SEED, n: int = N, exclude: tuple = ()) -> list[dict]:
    """`n` rows drawn at random from every answered (not refused) result of `runs`, leaving out `exclude` ids."""
    pool = sorted((r for run in runs for r in run["results"] if not r["refused"] and r["id"] not in exclude),
                  key=lambda r: r["id"])
    return sorted(random.Random(seed).sample(pool, n), key=lambda r: r["id"])


def render_sheet(rows: list[dict], questions: dict[str, str], reports: dict[str, str]) -> str:
    parts = [RULES, "Rows: " + ", ".join(r["id"] for r in rows) + ".\n"]
    for r in rows:
        parts.append(f"---\n\n## Row {r['id']}\n\n**Question**\n\n{questions[r['id']]}\n\n**Answer**\n\n"
                     f"```text\n{r['answer_text']}\n```\n\n**Cited reports**\n")
        cited = list(dict.fromkeys(r["cited_report_ids"]))
        if not cited:
            parts.append("The answer cites no report.\n")
        for rid in cited:
            parts.append(f"Report {rid}\n\n```text\n{reports.get(rid, '[no such report]')}\n```\n")
    return "\n".join(parts)


def score(mine: dict[str, str], judged: dict[str, str]) -> dict | None:
    """The pass rule, or None unless all N rows carry a label."""
    if len(mine) != N or any(v not in VERDICTS for v in mine.values()):
        return None
    bad = [i for i in mine if judged[i] != mine[i]]
    false_passes = sum(judged[i] == "faithful" for i in bad)
    agree = N - len(bad)
    return {"agree": agree, "false_passes": false_passes, "false_fails": len(bad) - false_passes,
            "disagreements": bad, "passed": agree >= MIN_AGREE and false_passes <= MAX_FALSE_PASS}


def _load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["draw", "score"])
    ap.add_argument("runs", nargs="+")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if a.command == "draw":
        if len(a.runs) != 1:
            sys.exit("the draw takes the held-out run only (tuning rows are out of the pool, see EXPERIMENTS.md)")
        if LABELS_PATH.exists():
            sys.exit(f"{LABELS_PATH} already exists; the draw is made once")
        runs = [_load(p) for p in a.runs]
        check_runs_for_draw(runs)
        rows = draw(runs)
        questions = {q["id"]: q["question"] for q in load_golden(GOLDEN_PATH, "all")}
        SHEET_PATH.write_text(render_sheet(rows, questions, reports_by_id()), encoding="utf-8")
        with open(LABELS_PATH, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["id", "my_label"])
            w.writerows([r["id"], ""] for r in rows)
        print(f"wrote {SHEET_PATH} and {LABELS_PATH}")
        return

    with open(LABELS_PATH, encoding="utf-8-sig", newline="") as f:
        mine = {r["id"]: r["my_label"].strip().lower() for r in csv.DictReader(f)}
    judged = {r["id"]: r["faithfulness"]["verdict"] for p in a.runs for r in _load(p)["results"]}
    got = score(mine, judged)
    if got is None:
        sys.exit(f"not all {N} rows are labelled faithful or unfaithful; no verdicts are shown")
    print(f"{'id':6} {'mine':11} {'judge':11}")
    for i, v in mine.items():
        print(f"{i:6} {v:11} {judged[i]:11}{'  <-- differs' if i in got['disagreements'] else ''}")
    print(f"\nagreement {got['agree']}/{N} (pass: at least {MIN_AGREE})   false passes {got['false_passes']} "
          f"(pass: at most {MAX_FALSE_PASS})   false fails {got['false_fails']}")
    print("PASSED" if got["passed"] else "BELOW THE PASS RULE")


if __name__ == "__main__":
    main()
