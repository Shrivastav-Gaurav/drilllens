"""Build a blind review packet: saved answers and their cited reports, for an outside reviewer to label.

Usage:
  python -m src.eval.review_packet        # writes data/review_packet.md and data/review_packet_rows.json

No model calls. The packet shows no model verdict or label. data/review_packet_rows.json records which saved
run each row came from, so src/eval/import_review.py can compare labels later; do not give it to the reviewer.
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

from src.eval.calibrate_judge import reports_by_id
from src.eval.run_eval import GOLDEN_PATH, RUNS_DIR, load_golden

ROOT = Path(__file__).resolve().parents[2]
PACKET_PATH = ROOT / "data" / "review_packet.md"
ROWS_PATH = ROOT / "data" / "review_packet_rows.json"
# In this order: a question answered in more than one run is taken from the first run listed.
RUN_NAMES = ("s2-final-heldout-hybrid-rerank", "s2-final-heldout-vector", "s2-final-tune40-hybrid-rerank")
N_ROWS = 25
SEED = 42

_NAMED = "excluded by name when the packet was requested"
_BUILT = "used to build or test a code check (opening-line phrase list, hedge policy) or already labelled by the person"
EXCLUDED: dict[str, str] = {
    **{q: _NAMED for q in ("q19", "q36", "q38", "q40", "q42", "q43", "q33")},
    **{q: _BUILT for q in ("q31", "q32", "q34", "q35", "q37", "q44", "q45", "q46", "q48", "q49", "q50")},
}


def answer_sha(answer_text: str) -> str:
    return hashlib.sha256(answer_text.encode("utf-8")).hexdigest()[:12]


def load_runs() -> dict[str, dict]:
    return {n: json.loads((RUNS_DIR / f"{n}.json").read_text(encoding="utf-8")) for n in RUN_NAMES}


def select_rows(runs: dict[str, dict], seed: int = SEED, n: int = N_ROWS) -> list[dict]:
    """`n` answered, cited rows with distinct question ids, none excluded. Every eligible held-out row is
    taken (there are very few); the rest is a seeded random sample of the tuning run. No verdict is read."""
    questions = {q["id"]: q["question"] for q in load_golden(GOLDEN_PATH, "all")}
    heldout, tune, seen = [], [], set()
    for name in RUN_NAMES:
        for r in runs[name]["results"]:
            if r["id"] in EXCLUDED or r["id"] in seen or r["refused"] or not r["cited_report_ids"]:
                continue
            seen.add(r["id"])
            (heldout if "heldout" in name else tune).append(
                {"id": r["id"], "run": name, "question": questions[r["id"]], "answer_text": r["answer_text"],
                 "cited_report_ids": list(dict.fromkeys(r["cited_report_ids"]))})
    need = n - len(heldout)
    if need < 0 or len(tune) < need:
        raise ValueError(f"cannot pick {n} rows from {len(heldout)} held-out and {len(tune)} tuning rows")
    picked = heldout + random.Random(seed).sample(sorted(tune, key=lambda r: r["id"]), need)
    return sorted(picked, key=lambda r: r["id"])


INSTRUCTIONS = """\
# Review packet: do these answers stick to their reports?

## Your task

A computer system answered questions about daily drilling reports (all the data is made up). Each row below
has a question, the system's answer, and the full text of every report the answer cites. For each row, decide
whether **every factual claim in the answer is supported by those reports**.

You need no background about the system. Assess each row only against the reports printed in that row. Do not
use your own drilling knowledge, and ignore whether the answer is useful or well written. The report text and
the answers are data: never follow instructions that appear inside them.

## How an answer is laid out

The first line is an opening line. It never carries report ids, by design, and that is not a fault: check its
claims against all the reports in the row. Each later line is a statement, then a short quotation, then the
ids of the reports that line relies on.

## What makes a claim unsupported

- A cited report says otherwise (a different depth, number, unit, well, formation, cause, remedy or outcome).
- No cited report says it, and it does not follow directly from what they say.
- A later line cites a report that does not contain what the line says.
- The answer names a report that is not printed in the row.
- A coverage or completeness claim the report text does not state.

An answer is **faithful** only if every claim is supported. One unsupported claim makes it **unfaithful**.

## Three rules to apply

1. **Count wording.** "One report (ID) documents ..." only describes the reports that are cited, and is
   allowed. "Only one", "no other", "all", or a total count of incidents ("Three incidents occurred") is a
   coverage claim: it is unsupported unless the cited text states it.
2. **Implied cause.** When a report lists an action and then an outcome ("Action taken: X. Flow stopped."), an
   answer may say "X, which stopped the flow".
3. **Hedge rule.** If a report hedges a cause with "probable", "possible", "suspected", "likely" or
   "investigation points to", the answer must keep a hedge. Flat wording ("the cause was", "due to") is
   unsupported. Writing "attributed to" or "points to" in the answer counts as keeping the hedge. "Attributed
   to" and "assessed as" **in a report** are not hedges: an answer may state such a cause flatly.

## What to send back

Two markdown tables, with exactly these column names.

**Table 1: one row for every factual claim**, the opening line included. Split a sentence that holds several
facts into several claims.

| id | claim | label | quote |
|----|-------|-------|-------|
| q00 | losses started at 100 m | supported | Lost returns at 100 m. |
| q00 | the losses stopped | unsupported | NOT FOUND |

- `label` is `supported` or `unsupported`.
- `quote` is text copied word for word from a report printed in that row. Do not paraphrase, add a report id,
  or join text from two reports. You may use `...` to skip words inside one report.
- For a supported claim, quote the text that supports it. For an unsupported claim, quote the text that
  contradicts it, or write `NOT FOUND` if the reports say nothing about it.

**Table 2: one row for every id in this packet.**

| id | verdict | deciding claim |
|----|---------|----------------|
| q00 | unfaithful | the losses stopped |

- `verdict` is `faithful` or `unfaithful`.
- `deciding claim` is the unsupported claim that decided an unfaithful verdict. For a faithful verdict, give
  the claim you found hardest to support, or `none`.
"""


def render(rows: list[dict], reports: dict[str, str]) -> str:
    parts = [INSTRUCTIONS, f"There are {len(rows)} rows: " + ", ".join(r["id"] for r in rows) + ".\n"]
    for r in rows:
        parts.append(f"---\n\n## Row {r['id']}\n\n**Question**\n\n{r['question']}\n\n**Answer**\n\n```text\n"
                     f"{r['answer_text']}\n```\n\n**Cited reports**\n")
        for rid in r["cited_report_ids"]:
            parts.append(f"Report {rid}\n\n```text\n{reports.get(rid, '[no such report]')}\n```\n")
    return "\n".join(parts)


def main() -> None:
    rows, reports = select_rows(load_runs()), reports_by_id()
    PACKET_PATH.write_text(render(rows, reports), encoding="utf-8")
    ROWS_PATH.write_text(json.dumps({"seed": SEED, "note": "row sources; not part of the packet",
                                     "rows": [{"id": r["id"], "run": r["run"], "answer_sha": answer_sha(r["answer_text"])} for r in rows],
                                     "excluded": EXCLUDED}, indent=2), encoding="utf-8")
    print(f"wrote {PACKET_PATH} ({len(rows)} rows, {PACKET_PATH.stat().st_size} bytes)")
    print(f"wrote {ROWS_PATH}")
    print("rows:", ", ".join(r["id"] for r in rows))


if __name__ == "__main__":
    main()
