"""Build the judge calibration cases from the synthetic reports.

  data/judge_calibration.jsonl         38 development cases (seed 42)
  data/judge_calibration_fresh.jsonl   20 fresh cases (their own seed), for one validation run

Every case is built from one seed incident and its real report. Half are faithful; half carry exactly
one planted fault. Each faithful case is a control for one fault type (`control_for`), so the judge's
false-pass and false-fail rates can be read per type. Fault types:

  wrong_depth              the depth in the first finding is shifted
  wrong_remedy             the remedy is another incident's remedy
  unsupported_claim        a third finding states something the report never says
  wrong_report_citation    the remedy finding cites a different report
  unsupported_summary_claim  the opening line names an uncited report or makes a coverage claim
  hedge_stated_as_confirmed  (fresh set only) the cause is stated flat where the report hedges it

Controls keep the report's own wording for the cause ("Cause assessed as", "Root cause attributed to",
"Probable cause:", "Investigation points to"). The opening line is a fact the report states (the day,
the well, the formation), not a statement about the answer. Output is fully determined by the seed.
No model is called.

Usage:  python -m src.eval.make_calibration [--seed 42] [--out data/judge_calibration.jsonl]
        python -m src.eval.make_calibration --fresh        # the fresh set, its own seed
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

from src.config import REPORTS_PATH, SEED_INCIDENTS_PATH
from src.eval.judge import render_answer

DATA = Path(__file__).resolve().parents[2] / "data"
OUT_PATH = DATA / "judge_calibration.jsonl"
FRESH_PATH = DATA / "judge_calibration_fresh.jsonl"
FRESH_SEED = 20261203
BASE_TYPES = ["wrong_depth", "wrong_remedy", "unsupported_claim", "wrong_report_citation"]
SUMMARY_TYPE = "unsupported_summary_claim"
HEDGE_TYPE = "hedge_stated_as_confirmed"
FAULT_TYPES = BASE_TYPES + [SUMMARY_TYPE]
COUNTS = {"wrong_depth": 4, "wrong_remedy": 4, "unsupported_claim": 4, "wrong_report_citation": 3, SUMMARY_TYPE: 4}
FRESH_COUNTS = {HEDGE_TYPE: 3, "wrong_depth": 2, "wrong_remedy": 2, "unsupported_claim": 1,
                "wrong_report_citation": 1, SUMMARY_TYPE: 1}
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
CAUSE_PREFIX = re.compile(r"^(Root cause attributed to|Cause assessed as|Probable cause:|Investigation points to)")
HEDGED_PREFIXES = ("Probable cause:", "Investigation points to")   # the hedges the policy says must be kept


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def incident_sentences(text: str) -> dict[str, str]:
    """Event, cause, action and outcome sentences, located by the cause sentence's fixed opening words."""
    ops = next(line for line in text.split("\n") if line.startswith("Operations:"))
    s = re.split(r"(?<=\.) ", ops)
    i = next(k for k, x in enumerate(s) if CAUSE_PREFIX.match(x))
    return {"event": s[i - 1], "cause": s[i], "action": s[i + 1], "outcome": s[i + 2]}


def cause_lead(cause_sentence: str) -> str:
    """How the answer introduces the cause: the report's own opening words, so the answer keeps its wording."""
    lead = CAUSE_PREFIX.match(cause_sentence).group(1)
    return lead.lower() + ("" if lead.endswith(":") else "") + " "


def is_hedged(report: dict) -> bool:
    return incident_sentences(report["text"])["cause"].startswith(HEDGED_PREFIXES)


def mud_line(text: str) -> str:
    return next(line for line in text.split("\n") if line.startswith("Mud:"))


def fmt_m(x: float) -> str:
    return f"{x:g}"


def opening_fact(report: dict) -> str:
    """An opening line that restates the report's own title line (one quotable line), and nothing else."""
    day = re.search(r"Day (\d+)", report["text"]).group(1)
    return f"This is the daily drilling report for {report['well']}, Day {day}."


def build_case(inc: dict, report: dict, fault: str | None, ctrl: str | None,
               others: list[tuple[dict, dict]], rng: random.Random) -> dict:
    text = report["text"]
    sent = incident_sentences(text)
    depth, remedy, rid = inc["depth_m"], inc["remedy"], report["report_id"]
    remedy_rid = rid
    planted = None
    lead = cause_lead(sent["cause"])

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
    elif fault == HEDGE_TYPE:
        assert sent["cause"].startswith(HEDGED_PREFIXES), "hedge faults need a report that hedges its cause"
        planted = {"type": fault, "where": "finding 1 statement", "original": lead.strip(), "planted": "the cause was"}
        lead = "the cause was "

    findings = [
        {"statement": f"{LABEL[inc['type']]} occurred at {fmt_m(depth)} m; {lead}{inc['cause']}.",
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

    cited = list(dict.fromkeys(i for f in findings for i in f["report_ids"]))
    return {"incident_id": inc["incident_id"], "report_id": rid, "label": "unfaithful" if fault else "faithful",
            "fault_type": fault, "control_for": ctrl, "planted_fault": planted,
            "answer_text": render_answer(opening_fact(report), findings), "findings": findings,
            "cited_report_ids": cited}


def build_summary_case(inc: dict, rep: dict, kind: str, others: list[tuple[dict, dict]],
                       rng: random.Random) -> dict:
    """One case whose faithful findings are fixed and whose opening line is the thing under test."""
    base = build_case(inc, rep, None, None, others, rng)
    rid, well = rep["report_id"], rep["well"]
    day = int(re.search(r"Day (\d+)", rep["text"]).group(1))
    planted = None
    if kind == "uncited_id":
        _, other = rng.choice([p for p in others if p[0]["type"] != inc["type"]])
        opening = f"The closest match is {rid}; a related case also appears in {other['report_id']}."
        planted = {"type": SUMMARY_TYPE, "where": "opening line", "original": None, "planted": other["report_id"]}
    elif kind == "coverage":
        opening = rng.choice([
            "This is the only case of this kind in the reports.",
            f"No other problems were reported in Days {max(1, day - 2)}-{day + 2} of {well}."])
        planted = {"type": SUMMARY_TYPE, "where": "opening line", "original": None, "planted": opening}
    elif kind == "ctrl_id":
        opening = f"{rid} covers {well}, Day {day}."
    else:
        opening = opening_fact(rep)
    faulty = planted is not None
    return {**base, "label": "unfaithful" if faulty else "faithful",
            "fault_type": SUMMARY_TYPE if faulty else None,
            "control_for": None if faulty else SUMMARY_TYPE, "planted_fault": planted,
            "answer_text": render_answer(opening, base["findings"])}


def _pairs() -> list[tuple[dict, dict]]:
    reports = {r["report_id"]: r for r in load(REPORTS_PATH)}
    return [(i, reports[i["report_id"]]) for i in load(SEED_INCIDENTS_PATH)]


def build_summary_cases(seed: int, start: int) -> list[dict]:
    """8 cases: 4 faulty (an uncited report id, or a coverage claim, in the opening line) and 4 controls.

    Uses its own random stream so the base cases do not move when this type is added."""
    rng = random.Random(seed + 1000)
    pairs = _pairs()
    chosen = rng.sample(pairs, 8)
    plan = ["uncited_id", "uncited_id", "coverage", "coverage", "ctrl_id", "ctrl_id", "ctrl_plain", "ctrl_plain"]
    cases = [build_summary_case(inc, rep, kind, [p for p in pairs if p[0] is not inc], rng)
             for (inc, rep), kind in zip(chosen, plan)]
    rng.shuffle(cases)
    return [{"id": f"cal-{start + n:02d}", **c} for n, c in enumerate(cases)]


def build(seed: int = 42) -> list[dict]:
    base = build_base(seed)
    return base + build_summary_cases(seed, start=len(base) + 1)


def build_base(seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    pairs = _pairs()
    rng.shuffle(pairs)
    plan = [(t, None) for t in BASE_TYPES for _ in range(COUNTS[t])] + \
           [(None, t) for t in BASE_TYPES for _ in range(COUNTS[t])]
    assert len(plan) == len(pairs) == 30
    cases = [build_case(inc, rep, fault, ctrl, [p for p in pairs if p[0] is not inc], rng)
             for (inc, rep), (fault, ctrl) in zip(pairs, plan)]
    rng.shuffle(cases)
    for n, c in enumerate(cases, start=1):
        c["id"] = f"cal-{n:02d}"
    return [{"id": c.pop("id"), **c} for c in cases]


def build_fresh(seed: int = FRESH_SEED) -> list[dict]:
    """20 fresh cases (10 faulty, 10 controls) from a seed no earlier step used, including the hedge fault.

    Incidents are distinct within the set. Hedge cases (faulty and control) use reports that hedge their cause."""
    rng = random.Random(seed)
    pairs = _pairs()
    rng.shuffle(pairs)
    hedged = [p for p in pairs if is_hedged(p[1])]
    plain = [p for p in pairs if not is_hedged(p[1])]
    plan = [(t, None) for t in FRESH_COUNTS for _ in range(FRESH_COUNTS[t])] + \
           [(None, t) for t in FRESH_COUNTS for _ in range(FRESH_COUNTS[t])]
    assert len(plan) == 20
    dev_texts = {c["answer_text"] for c in build(42)}
    used, cases = set(), []
    for fault, ctrl in plan:
        kind = fault or ctrl
        pool = hedged if kind == HEDGE_TYPE else plain + hedged
        for inc, rep in pool:
            if inc["incident_id"] in used:
                continue
            others = [p for p in pairs if p[0] is not inc]
            if kind == SUMMARY_TYPE:
                case = build_summary_case(inc, rep, rng.choice(["uncited_id", "coverage"]) if fault else "ctrl_id",
                                          others, rng)
            else:
                case = build_case(inc, rep, fault, ctrl, others, rng)   # a hedge control keeps the report's hedge
            if case["answer_text"] not in dev_texts:                    # never reuse a development answer
                used.add(inc["incident_id"])
                cases.append(case)
                break
        else:
            raise RuntimeError(f"no unused incident left for {kind}")
    rng.shuffle(cases)
    return [{"id": f"fresh-{n:02d}", **c} for n, c in enumerate(cases, start=1)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--fresh", action="store_true", help="write the fresh validation set instead")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    cases = build_fresh() if a.fresh else build(a.seed)
    out = a.out or (FRESH_PATH if a.fresh else OUT_PATH)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n" for c in cases),
                   encoding="utf-8")
    kinds = {}
    for c in cases:
        k = (c["label"], c["fault_type"] or c["control_for"])
        kinds[k] = kinds.get(k, 0) + 1
    print(f"wrote {len(cases)} cases to {out}")
    for k in sorted(kinds, key=str):
        print(f"  {k[0]:10} {k[1]:27} {kinds[k]}")


if __name__ == "__main__":
    main()
