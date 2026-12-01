"""Build data/judge_calibration.jsonl: 30 answer cases with planted faults, from the synthetic reports.

Every case is built from one seed incident and its real report. 15 cases are faithful; 15 carry
exactly one planted fault. There are four fault types, and each faithful case is a control for one
of them (`control_for`), so the judge's false-pass and false-fail rates can be read per type:

  wrong_depth           the depth in the first finding is shifted
  wrong_remedy          the remedy is another incident's remedy
  unsupported_claim     a third finding states something the report never says
  wrong_report_citation the remedy finding cites a different report

Output is fully determined by --seed (default 42). No model is called.

Usage:  python -m src.eval.make_calibration [--seed 42] [--out data/judge_calibration.jsonl]
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

from src.config import REPORTS_PATH, SEED_INCIDENTS_PATH
from src.eval.judge import render_answer

OUT_PATH = Path(__file__).resolve().parents[2] / "data" / "judge_calibration.jsonl"
FAULT_TYPES = ["wrong_depth", "wrong_remedy", "unsupported_claim", "wrong_report_citation"]
COUNTS = {"wrong_depth": 4, "wrong_remedy": 4, "unsupported_claim": 4, "wrong_report_citation": 3}
LABEL = {"lost_circulation": "A lost circulation event", "stuck_pipe": "A stuck pipe event",
         "kick": "A kick", "equipment_failure": "An equipment failure", "other": "An operational problem"}
# (claim, key token that must not appear in the report text)
UNSUPPORTED = [
    ("The crew also ran a gyro survey to confirm the hole trajectory.", "gyro"),
    ("A full BOP pressure test was carried out after the event.", "pressure test"),
    ("The operator notified the regulator within 24 hrs.", "regulator"),
    ("A fishing run recovered a junk basket from the hole.", "junk basket"),
    ("The rig crew was rotated early because of the event.", "rotated"),
]


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def incident_sentences(text: str) -> dict[str, str]:
    """The last four sentences of the Operations line are event, cause, action and outcome."""
    ops = next(line for line in text.split("\n") if line.startswith("Operations:"))
    s = re.split(r"(?<=\.) ", ops)
    return {"event": s[-4], "cause": s[-3], "action": s[-2], "outcome": s[-1]}


def mud_line(text: str) -> str:
    return next(line for line in text.split("\n") if line.startswith("Mud:"))


def fmt_m(x: float) -> str:
    return f"{x:g}"


def build_case(inc: dict, report: dict, fault: str | None, ctrl: str | None,
               others: list[tuple[dict, dict]], rng: random.Random) -> dict:
    text = report["text"]
    sent = incident_sentences(text)
    day = re.search(r"Day (\d+)", text).group(1)
    depth, remedy, rid = inc["depth_m"], inc["remedy"], report["report_id"]
    remedy_rid = rid
    planted = None

    if fault == "wrong_depth":
        shift = rng.choice([-1, 1]) * rng.randint(20, 180)
        new = max(1.0, depth + shift)
        planted = {"type": fault, "where": "finding 1 statement", "original": fmt_m(depth), "planted": fmt_m(new)}
        depth = new
    elif fault == "wrong_remedy":
        pool = [i for i, _ in others if i["type"] != inc["type"]]
        other = rng.choice(pool)
        planted = {"type": fault, "where": "finding 2 statement", "original": remedy, "planted": other["remedy"]}
        remedy = other["remedy"]
    elif fault == "wrong_report_citation":
        pool = [(i, r) for i, r in others if i["type"] != inc["type"] and inc["remedy"] not in r["text"]]
        _, wrong = rng.choice(pool)
        planted = {"type": fault, "where": "finding 2 report_ids", "original": rid, "planted": wrong["report_id"]}
        remedy_rid = wrong["report_id"]

    findings = [
        {"statement": f"{LABEL[inc['type']]} occurred at {fmt_m(depth)} m; cause: {inc['cause']}.",
         "quote": sent["event"], "report_ids": [rid]},
        {"statement": f"The crew {remedy}.", "quote": sent["outcome"], "report_ids": [remedy_rid]},
    ]
    if fault == "unsupported_claim":
        usable = [c for c in UNSUPPORTED if c[1] not in text.lower()]
        claim, _ = rng.choice(usable)
        planted = {"type": fault, "where": "finding 3 statement", "original": None, "planted": claim}
        findings.append({"statement": claim, "quote": sent["event"], "report_ids": [rid]})
    elif ctrl == "unsupported_claim":
        mud = mud_line(text)
        findings.append({"statement": f"The mud in use was {mud[len('Mud: '):].rstrip('.')}.",
                         "quote": mud, "report_ids": [rid]})

    summary = f"One prior case in {report['well']} (Day {day}) matches the question."
    cited = list(dict.fromkeys(i for f in findings for i in f["report_ids"]))
    return {"incident_id": inc["incident_id"], "report_id": rid, "label": "unfaithful" if fault else "faithful",
            "fault_type": fault, "control_for": ctrl, "planted_fault": planted,
            "answer_text": render_answer(summary, findings), "findings": findings,
            "cited_report_ids": cited}


def build(seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    incidents = load(SEED_INCIDENTS_PATH)
    reports = {r["report_id"]: r for r in load(REPORTS_PATH)}
    pairs = [(i, reports[i["report_id"]]) for i in incidents]
    rng.shuffle(pairs)
    plan = [(t, None) for t in FAULT_TYPES for _ in range(COUNTS[t])] + \
           [(None, t) for t in FAULT_TYPES for _ in range(COUNTS[t])]
    assert len(plan) == len(pairs) == 30
    cases = [build_case(inc, rep, fault, ctrl, [p for p in pairs if p[0] is not inc], rng)
             for (inc, rep), (fault, ctrl) in zip(pairs, plan)]
    rng.shuffle(cases)
    for n, c in enumerate(cases, start=1):
        c["id"] = f"cal-{n:02d}"
    return [{"id": c.pop("id"), **c} for c in cases]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    a = ap.parse_args()
    cases = build(a.seed)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("".join(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n" for c in cases),
                     encoding="utf-8")
    kinds = {}
    for c in cases:
        k = (c["label"], c["fault_type"] or c["control_for"])
        kinds[k] = kinds.get(k, 0) + 1
    print(f"wrote {len(cases)} cases to {a.out}")
    for k in sorted(kinds, key=str):
        print(f"  {k[0]:10} {k[1]:22} {kinds[k]}")


if __name__ == "__main__":
    main()
