"""Read a reviewer's tables for data/review_packet.md, check every quote, and list the disagreements.

Usage:
  python -m src.eval.import_review REVIEW.md

REVIEW.md holds the two tables the packet asks for (claims, then verdicts); other text is ignored. No model
calls and nothing is written. Every quote is compared with the text of the reports that row cites (case and
spacing are ignored; "..." may skip words inside one report). Then each row where the judge, the Opus labeler
and the reviewer do not all agree gets a two-line summary. Judge verdicts are model-judged and Opus labels are
model-labelled; the Opus column is empty for rows the labeler never saw. Exit code 1 if any check fails.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

from src.eval.calibrate_judge import reports_by_id
from src.eval.judge import NOT_FOUND, quote_is_verbatim
from src.eval.judge_review import CSV_PATH
from src.eval.review_packet import ROWS_PATH, answer_sha, load_runs

CLAIM_HEADER = ["id", "claim", "label", "quote"]
VERDICT_HEADER = ["id", "verdict", "deciding claim"]
LABELS = ("supported", "unsupported")
VERDICTS = ("faithful", "unfaithful")


def _cell(x: str) -> str:
    x = x.replace("\\|", "|").strip().replace("**", "").strip().strip("`").strip()
    if len(x) > 1 and x[0] in "\"“" and x[-1] in "\"”":
        x = x[1:-1].strip()
    return x


def _cells(line: str) -> list[str] | None:
    line = line.strip()
    if not line.startswith("|"):
        return None
    return [_cell(c) for c in re.split(r"(?<!\\)\|", line.strip("|"))]


def parse_review(text: str) -> dict:
    """{"claims": [...], "verdicts": [...], "bad_lines": [...]} from every table with one of the two headers."""
    claims, verdicts, bad, table = [], [], [], None
    for line in text.splitlines():
        cells = _cells(line)
        if cells is None:
            table = None
            continue
        lowered = [c.lower() for c in cells]
        if lowered in (CLAIM_HEADER, VERDICT_HEADER):
            table = lowered
            continue
        if table is None or all(re.fullmatch(r":?-+:?", c) for c in cells):
            continue
        if len(cells) != len(table):
            bad.append(line.strip())
        elif table == CLAIM_HEADER:
            claims.append({"id": cells[0], "claim": cells[1], "label": cells[2].lower(), "quote": cells[3]})
        else:
            verdicts.append({"id": cells[0], "verdict": cells[1].lower(), "deciding": cells[2]})
    return {"claims": claims, "verdicts": verdicts, "bad_lines": bad}


def check_review(review: dict, rows: dict[str, dict], reports: dict[str, str]) -> list[str]:
    """Everything wrong with the reviewer's tables, one line each. Empty means every check passed."""
    out = [f"could not read this table line: {x}" for x in review["bad_lines"]]
    unsupported: dict[str, int] = {}
    claimed: set[str] = set()
    for c in review["claims"]:
        rid = c["id"]
        if rid not in rows:
            out.append(f"{rid}: not a row in the packet")
            continue
        claimed.add(rid)
        if c["label"] not in LABELS:
            out.append(f"{rid}: claim label {c['label']!r} is not supported or unsupported")
            continue
        unsupported[rid] = unsupported.get(rid, 0) + (c["label"] == "unsupported")
        quote = c["quote"]
        if not quote or quote.upper().startswith(NOT_FOUND):
            if c["label"] == "supported":
                out.append(f"{rid}: supported claim has no quote: {c['claim']}")
        elif not any(quote_is_verbatim(quote, reports.get(i, "")) for i in rows[rid]["cited_report_ids"]):
            out.append(f"{rid}: quote is not word for word in a cited report: {quote!r} (claim: {c['claim']})")
    seen: dict[str, str] = {}
    for v in review["verdicts"]:
        rid = v["id"]
        if rid not in rows:
            out.append(f"{rid}: not a row in the packet")
            continue
        if rid in seen:
            out.append(f"{rid}: more than one verdict")
        if v["verdict"] not in VERDICTS:
            out.append(f"{rid}: verdict {v['verdict']!r} is not faithful or unfaithful")
        else:
            seen.setdefault(rid, v["verdict"])
    for rid in rows:
        if rid not in seen:
            out.append(f"{rid}: no verdict")
        elif rid not in claimed:
            out.append(f"{rid}: verdict given but no claims listed")
        elif seen[rid] == "unfaithful" and not unsupported.get(rid):
            out.append(f"{rid}: verdict is unfaithful but no claim is labelled unsupported")
        elif seen[rid] == "faithful" and unsupported.get(rid):
            out.append(f"{rid}: verdict is faithful but a claim is labelled unsupported")
    return list(dict.fromkeys(out))


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=\.)\s+", " ".join(text.split()))[0]


def disagreements(review: dict, rows: dict[str, dict], bad_quote_ids: set[str] = frozenset()) -> list[dict]:
    """Rows where the labels that exist (judge, Opus, reviewer) are not all the same, with two lines each."""
    theirs = {}
    for v in review["verdicts"]:
        if v["verdict"] in VERDICTS:
            theirs.setdefault(v["id"], v)
    out = []
    for rid, row in rows.items():
        if rid not in theirs:
            continue
        mine = theirs[rid]
        labels = [x for x in (row["judge"], row["opus"], mine["verdict"]) if x]
        if len(set(labels)) < 2:
            continue
        opus = f"Opus says {row['opus']}" if row["opus"] else "Opus: no label"
        flag = " (reviewer quotes failed the check)" if rid in bad_quote_ids else ""
        out.append({"id": rid, "summary": [
            f"{rid}: judge says {row['judge']}, {opus}, reviewer says {mine['verdict']}{flag}.",
            f"Reviewer's deciding claim: {mine['deciding']}. Judge's reason: {_first_sentence(row['judge_reason'])}",
        ]})
    return out


def load_packet_rows(rows_path: Path = ROWS_PATH, csv_path: Path = CSV_PATH) -> dict[str, dict]:
    """The packet's rows joined to the saved judge verdict and, where one exists, the saved Opus label."""
    runs = load_runs()
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        labelled = {(r["id"], r["answer"]): r["opus_label"] for r in csv.DictReader(f)}
    out = {}
    for ref in json.loads(rows_path.read_text(encoding="utf-8"))["rows"]:
        r = next(x for x in runs[ref["run"]]["results"] if x["id"] == ref["id"])
        if answer_sha(r["answer_text"]) != ref["answer_sha"]:
            raise ValueError(f"{ref['id']}: the answer in {ref['run']} changed since the packet was built")
        f = r["faithfulness"]
        opus = labelled.get((ref["id"], r["answer_text"]))
        out[ref["id"]] = {"cited_report_ids": r["cited_report_ids"], "judge": f["verdict"],
                          "judge_reason": f["reason"], "opus": opus if opus in VERDICTS else None,
                          "judge_variant": runs[ref["run"]]["faithfulness_meta"].get("judge_variant")}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("review", type=Path, help="markdown file with the reviewer's two tables")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    review = parse_review(a.review.read_text(encoding="utf-8-sig"))
    rows, reports = load_packet_rows(), reports_by_id()

    problems = check_review(review, rows, reports)
    quote_problems = {p.split(":")[0] for p in problems if "word for word" in p or "has no quote" in p}
    print(f"rows in packet: {len(rows)}   verdicts read: {len(review['verdicts'])}   "
          f"claims read: {len(review['claims'])}")
    print(f"\nchecks failed: {len(problems)}")
    for p in problems:
        print(f"  {p}")

    found = disagreements(review, rows, quote_problems)
    variants = sorted({r["judge_variant"] for r in rows.values() if r["judge_variant"]})
    print(f"\njudge verdicts are model-judged ({', '.join(variants)}); "
          f"Opus labels exist for {sum(bool(r['opus']) for r in rows.values())} of {len(rows)} rows")
    print(f"rows with a disagreement: {len(found)}")
    for d in found:
        print(f"\n{d['summary'][0]}\n{d['summary'][1]}")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
