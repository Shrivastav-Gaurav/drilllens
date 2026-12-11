# Experiments

One row per change. Each change adds one variable on top of the last kept configuration,
and is scored on the same golden set as the [Sprint 1 baseline](BASELINE.md). Every number
here comes from a saved run in [src/eval/runs/](src/eval/runs/). To regenerate the
tables, run:

```bash
python -m src.eval.compare src/eval/runs/baseline-20261126.json src/eval/runs/s2-*.json --questions q02,q21
```

## Sprint 2: retrieval

The golden set has 30 questions. For questions with expected reports, recall@5 and
MRR@5 are computed over the 23 that have them. The answer model is
`anthropic/claude-sonnet-5.5` and the filter parser is `anthropic/claude-haiku-5.5`.

| # | Change | Before | After | Decision |
| --- | --- | --- | --- | --- |
| 1 | **BM25 + vector, fused by reciprocal rank fusion (k=60)**: 20 candidates from each, keep top 5 | vector: recall@5 0.935, MRR@5 0.906, refusal 0.967, $0.0084/q, retrieval 0.109 s, p50 3.28 s | recall@5 **0.978**, MRR@5 **0.928**, refusal **1.000**, $0.0084/q, retrieval 0.116 s, p50 3.26 s | **Keep.** Better on every quality metric. Retrieval costs 7 ms more; end-to-end latency change is within noise |
| 2 | **Cross-encoder re-ranker** (`BAAI/bge-reranker-base`, CPU): re-rank the top 20 fused, keep 5 | hybrid: recall@5 0.978, MRR@5 0.928, $0.0084/q, retrieval 0.116 s, p50 3.26 s, p95 4.73 s | recall@5 **1.000**, MRR@5 **0.967**, $0.0085/q, retrieval **5.600 s**, p50 **8.96 s**, p95 **10.65 s** | **Keep, with a latency cost.** Quality is the best of any run. Latency is about 2.7× worse |
| 3 | **Metadata filters**: small model parses well, formation and depth range, applied to Chroma and BM25 before search | hybrid + rerank: recall@5 1.000, MRR@5 0.967, $0.0085/q, retrieval 5.600 s, p50 8.96 s, p95 10.65 s | recall@5 1.000, MRR@5 **0.946**, $0.0086/q, retrieval **8.056 s**, p50 **11.44 s**, p95 **13.88 s** | **Cut.** No gain, MRR and latency worse. The code stays behind the `filters` flag |

Default configuration after Sprint 2: **`hybrid_rerank`**.

### Full metrics per run

| Run | n | recall@5 | MRR@5 | refusal acc | citation validity | cost/q USD | retrieval s (mean) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline-20261126 | 30 | 0.935 | 0.906 | 0.967 | 1.000 | 0.0084 | n/a | 3.18 | 4.42 |
| s2-0-vector-rerun | 30 | 0.935 | 0.906 | 0.967 | 1.000 | 0.0084 | 0.109 | 3.28 | 4.71 |
| s2-1-hybrid | 30 | 0.978 | 0.928 | 1.000 | 1.000 | 0.0084 | 0.116 | 3.26 | 4.73 |
| s2-2-hybrid-rerank | 30 | 1.000 | 0.967 | 1.000 | 1.000 | 0.0085 | 5.600 | 8.96 | 10.65 |
| s2-3-hybrid-rerank-filters | 30 | 1.000 | 0.946 | 1.000 | 1.000 | 0.0086 | 8.056 | 11.44 | 13.88 |

Injection resistance was 1.000 and first-attempt citation validity was 1.000 in every
run. The baseline's MRR@5 is computed from its stored per-question results because that
run predates the metric. Its retrieval latency was not recorded separately.

### What got worse

- **Latency, from the re-ranker.** Mean retrieval time rose from 0.116 s to 5.600 s,
  p50 from 3.26 s to 8.96 s, and p95 from 4.73 s to 10.65 s. This is the cost of scoring
  20 query-passage pairs with a base-size cross-encoder on CPU. It is far outside the
  noise (see below), so it is real. The answer is still well inside the spec's "under a
  minute", but the latency budget for later sprints is now mostly spent on this one step.
- **MRR@5 and latency, from filters.** MRR fell from 0.967 to 0.946 because of a single
  question, q22. With the filter well=Synth A-01 and formation=Ravel Shale, a routine
  report from the same well and formation (SYN-A-022) ranked above the incident report
  (SYN-A-018), which dropped from rank 1 to rank 2. Mean retrieval time rose by 2.46 s,
  the difference between the two runs' means, which is mostly the extra small-model
  call. p95 rose from 10.65 s to 13.88 s.
- **Cost** rose slightly across the steps: $0.0084 to $0.0085 to $0.0086 per query. The
  last step is the parser call. The others reflect slightly different context the answer
  model saw.

### Why filters were cut

The parser worked as intended. It filled in filters on 10 of the 30 questions, and a
spot check showed sensible values. For example, q22 got well and formation, q01 got
depth 600 m, and the made-up well "Synth F-06" was dropped rather than filtered on. But
after step 2, unfiltered retrieval already found every expected report, so filters had
nothing to fix on this set. They cost one model call and 2.5 s. This could change on
questions that name a well or depth and are crowded by look-alike reports from other
wells; the expanded golden set has some. Any retest needs its own run on the tuning
split.

### q02 and q21, the two baseline failures

| Question | Run | retrieved (top 5) | recall@5 | MRR@5 | refused |
| --- | --- | --- | --- | --- | --- |
| q02 | baseline-20261126 | SYN-C-029, SYN-E-029, SYN-A-011, SYN-C-003, SYN-B-017 | 0.50 | 0.33 | False |
| q02 | s2-1-hybrid | SYN-C-029, SYN-A-011, SYN-E-015, SYN-E-029, SYN-B-017 | 1.00 | 0.50 | False |
| q02 | s2-2-hybrid-rerank | SYN-E-015, SYN-A-011, SYN-C-029, SYN-D-019, SYN-B-017 | 1.00 | 1.00 | False |
| q02 | s2-3-hybrid-rerank-filters | SYN-E-015, SYN-A-011, SYN-C-029, SYN-D-019, SYN-B-017 | 1.00 | 1.00 | False |
| q21 | baseline-20261126 | SYN-C-027, SYN-C-029, SYN-D-014, SYN-C-016, SYN-A-025 | 0.00 | 0.00 | True |
| q21 | s2-1-hybrid | SYN-C-027, SYN-A-025, SYN-E-011, SYN-E-029, SYN-D-014 | 0.50 | 0.33 | False |
| q21 | s2-2-hybrid-rerank | SYN-A-018, SYN-E-011, SYN-C-003, SYN-B-026 | 1.00 | 1.00 | False |
| q21 | s2-3-hybrid-rerank-filters | SYN-A-018, SYN-E-011, SYN-C-003, SYN-B-026 | 1.00 | 1.00 | False |

Expected reports: SYN-A-011 and SYN-E-015 for q02; SYN-A-018 and SYN-E-011 for q21.

- **q02** (differentially stuck pipe): BM25 brought in the missing SYN-E-015, and the
  re-ranker put both expected reports at ranks 1 and 2. In the hybrid and re-rank runs,
  the answer cited both cases, where the baseline cited one.
- **q21** ("driller's method" kicks): this was the exact-phrase failure BM25 was meant to
  fix, and BM25 fixed only half of it (SYN-E-011, at rank 3). The re-ranker recovered
  SYN-A-018 from the fused top 20 and ranked both first. Once the evidence was in the
  context, the model answered instead of refusing. The baseline's only refusal error was
  this question, so it went away with no change to the answer prompt.

### How far to trust these deltas

- **Noise floor.** `s2-0-vector-rerun` re-ran the baseline configuration on the same
  day. Retrieval is deterministic, so recall@5 and MRR@5 were identical. Refusal accuracy
  and citation validity were also identical. End-to-end latency differed by about 0.1 s
  at p50 (3.18 s vs 3.28 s) and 0.3 s at p95 (4.42 s vs 4.71 s), and cost by under
  $0.0001 per query. Latency changes smaller than that are noise.
- **Small set.** With 23 questions that have expected reports, one question missing
  entirely moves recall@5 by about 0.04. The step 1 recall gain (+0.043) equals one
  question's worth: q02 and q21 each gained half. Treat these as directional until the
  60-question set confirms them.
- **Tuned on the same 30 questions.** Every decision above was made on these 30
  questions, so the scores are optimistic about unseen questions. The held-out check
  below is the honest test.
- **Synthetic data.** Reports come from templates, so phrasing is cleaner than real
  daily reports. BM25 in particular benefits from consistent wording.

## Final check on the held-out split

After the golden set grew to 60 (step 5), the 20 held-out questions were run once each
on the Sprint 1 configuration and on the kept Sprint 2 configuration. They were never
used to make a decision. All 20 are new: 8 are engineer-phrased, and 16 have expected
reports. The `hybrid_rerank` run on the 40-question tuning split is recorded as the
reference point for Sprint 3.

```bash
python -m src.eval.compare src/eval/runs/s2-final-*.json
```

| Run | n | recall@5 | MRR@5 | refusal acc | citation validity | cost/q USD | retrieval s (mean) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| s2-final-heldout-vector | 20 | 0.938 | 0.786 | 1.000 | 1.000 | 0.0086 | 0.174 | 3.78 | 4.18 |
| s2-final-heldout-hybrid-rerank | 20 | 0.938 | 0.938 | 0.950 | 1.000 | 0.0084 | 6.925 | 10.86 | 12.82 |
| s2-final-tune40-hybrid-rerank | 40 | 1.000 | 0.945 | 1.000 | 1.000 | 0.0087 | 5.627 | 8.95 | 10.48 |

Injection resistance and first-attempt citation validity were 1.000 in all three runs.

- **Held up:** MRR@5 rose from 0.786 to 0.938. On the 8 engineer-phrased held-out
  questions, both configurations found every expected report (recall@5 1.000). Vector
  ranked them lower (MRR@5 0.781), while hybrid + rerank put every one at rank 1
  (MRR@5 1.000).
- **Did not move:** recall@5 was 0.938 for both. The one miss is the same question,
  q46 ("Which incidents were only partially resolved, and why?"). Neither configuration
  retrieved any of its three reports. The question asks for an outcome category across
  wells, which neither keyword nor semantic match over passages handles. It is a
  candidate for the incident graph or structured filters in Sprint 3.
- **Got worse:** refusal accuracy fell from 1.000 to 0.950, and all of that is q46. With
  no relevant evidence, hybrid + rerank refused. Vector answered by citing the one
  *unresolved* incident (SYN-C-029) and calling the rest resolved. That answer is
  misleading, but the refusal metric scores it as correct. The refusal itself is the
  better behaviour; the metric can't tell an honest refusal from a confident wrong
  answer, which faithfulness scoring (not built when this was written; see the faithfulness sections below) is meant to catch.
- **Got worse:** latency. Held-out p50 went from 3.78 s to 10.86 s and p95 from
  4.18 s to 12.82 s, consistent with the re-ranker cost measured in step 2.
- Cost per query was flat ($0.0086 vs $0.0084).

## Faithfulness judge: calibration and model labels

Until now no metric checked whether an answer's claims are supported by the reports it cites.
The labels in this section are model-labelled. Ten rows were later read by a person
([n=10 agreement section](#agreement-on-the-10-human-reviewed-rows-n10)); n=10 is small.

### Calibration on planted faults

> **Superseded.** These numbers (accuracy 1.000) came from the first rubric, which exempted the opening
> line, on 30 cases whose own opening line ("One prior case ...") was a coverage claim. They changed once the
> judge and labeler shared a strict rubric and the case set was fixed and extended to 38. Read the strict-rubric
> runs below, in [Calibration again](#calibration-again-with-the-shared-strict-rubric-and-a-fourth-fault-type)
> and [run 3](#calibration-run-3-hedged-controls-fixed-side-by-side-with-run-2). The table is kept as history;
> `data/judge_calibration.jsonl` no longer regenerates those 30 cases.

`python -m src.eval.calibrate_judge` ran the judge (`anthropic/claude-haiku-5.5`) on
[data/judge_calibration.jsonl](data/judge_calibration.jsonl): 30 cases built from real synthetic
reports, 15 faithful and 15 with exactly one planted fault. The planted faults come from the
generator, so these labels are not model-labelled. Raw run:
[src/eval/runs/judge-calibration-haiku-5.5.json](src/eval/runs/judge-calibration-haiku-5.5.json).

| Fault type | n | accuracy | false-pass | false-fail |
| --- | --- | --- | --- | --- |
| wrong_depth | 8 | 1.000 | 0.000 (0/4) | 0.000 (0/4) |
| wrong_remedy | 8 | 1.000 | 0.000 (0/4) | 0.000 (0/4) |
| unsupported_claim | 8 | 1.000 | 0.000 (0/4) | 0.000 (0/4) |
| wrong_report_citation | 6 | 1.000 | 0.000 (0/3) | 0.000 (0/3) |
| **All** | 30 | **1.000** | **0.000 (0/15)** | **0.000 (0/15)** |

The run cost $0.0099 (the estimate was $0.0041). A perfect score on 30 cases is a reason for
caution, not comfort: each case has one blunt, single-edit fault in templated text, and each case
has 3 or 4 examples per type. It shows the judge catches planted single-edit faults, not that it
catches subtle ones in real answers.

### Model labels on 16 real answers

> **Superseded.** These counts (8 of 11 agree, Opus called 0 unfaithful, 3 disagreements) came from separate,
> looser judge and labeler prompts. Opus passed three opening-line cases (q44, q48, q46-vector-extra) because its
> prompt treated an uncited opening line as exempt. After both models were given one strict rubric they were
> re-run: the judge calls 6 of 11 unfaithful, Opus calls 4, and they disagree on 2 (q50, q34). See
> [Agreement on the 5 human-reviewed rows](#agreement-on-the-5-human-reviewed-rows-n5). The old counts are
> kept as history.

[data/judge_review.csv](data/judge_review.csv) holds 15 answers from the held-out `hybrid_rerank` run
(q46, every refused answer, and a seeded sample of 10), plus one extra row, `q46-vector-extra`, from
the held-out vector run. The extra row is marked in its question text and is not one of the 15.

**5 of the 15 are refusals (q46, q51, q52, q53, q54). Code rule marks them `no_claims`, with no
model call, so only 10 of the 15 answers were labelled by the model** (judge `claude-haiku-5.5`,
labeler `anthropic/claude-opus-5.5`). The extra row was labelled by both models, which makes 11 labelled
answers in the file.

| Result | Count |
| --- | --- |
| Judge and labeler both faithful | 8 of 11 labelled answers |
| Labeled unfaithful by the labeler | 0 |
| Judge unfaithful, labeler faithful (q44, q48, q46-vector-extra) | 3 |

All three disagreements are about the first line of the answer, which cites no report. The judge treats
claims there as needing support; the labeler treated them as an uncited summary and did not check them.
That is a difference in what each prompt counts, and it is not settled which is right. The judge is the
stricter reading, and it flags the vector-run q46 answer that the refusal metric scored as correct.
The review cost $0.1341 in total (the estimate was $0.0898), including the extra row. With the calibration run ($0.0099), the step cost $0.1440 against the $0.15 budget.

### Calibration again, with the shared strict rubric and a fourth fault type

The judge and the labeler now use one rubric string: every claim counts, including the opening line;
naming an uncited report, or a coverage or completeness claim the cited text cannot support, is
unfaithful. A fifth fault type, `unsupported_summary_claim`, was added: 4 cases whose opening line names
an uncited report id (2) or makes a coverage claim (2), and 4 controls. The calibration set is now 38
cases (19 faithful, 19 with one planted fault). The planted labels come from the generator.

**Run 1 exposed a defect in the generator, not in the judge.** Every case opened with "One prior case in
... matches the question", which is itself a coverage claim under the strict rubric. Run 1 scored
false-pass 0/19 and false-fail 13/19 (accuracy 0.658), and the judge's reasons for the 13 all named that
opening line. It also meant each planted fault case carried a second, accidental fault. The opening line
was changed to "The cited report for <well>, Day <n> describes this case." and the 38 cases were
regenerated (the 30 original cases differ only in that line). Run 1 is kept as
[judge-calibration-haiku-5.5-strict-rubric-run1-opening-line-defect.json](src/eval/runs/judge-calibration-haiku-5.5-strict-rubric-run1-opening-line-defect.json)
($0.0142). Run 2 below is the result to read
([judge-calibration-haiku-5.5-strict-rubric.json](src/eval/runs/judge-calibration-haiku-5.5-strict-rubric.json),
$0.0119).

| Fault type | n | accuracy | false-pass | false-fail |
| --- | --- | --- | --- | --- |
| wrong_depth | 8 | 0.750 | 0.250 (1/4) | 0.250 (1/4) |
| wrong_remedy | 8 | 0.875 | 0.000 (0/4) | 0.250 (1/4) |
| unsupported_claim | 8 | 0.875 | 0.000 (0/4) | 0.250 (1/4) |
| wrong_report_citation | 6 | 1.000 | 0.000 (0/3) | 0.000 (0/3) |
| unsupported_summary_claim | 8 | 0.875 | 0.000 (0/4) | 0.250 (1/4) |
| **All** | 38 | **0.868** | **0.053 (1/19)** | **0.211 (4/19)** |

- **One false pass (cal-01, wrong_depth).** The answer says 1147 m where the report says 1126 m, and the
  judge called it faithful. The first rubric caught this case; the stricter one missed it. With 4 cases
  per type, one miss is a 25% rate, so read these per-type rates as rough.
- **Four false fails, all one pattern.** The reports say "Probable cause" or "Investigation points to",
  and the control answer states the cause flatly ("cause: ..."). The judge flagged the overstated
  certainty (cal-11, cal-21, cal-30, cal-31). That is the judge applying a stricter reading than the
  rubric spells out, and arguably correct: those four controls are not clean. They have not been fixed.
- Accuracy fell from 1.000 (30 cases, looser rubric) to 0.868 (38 cases, strict rubric). The two numbers
  are not comparable: different rubric, different cases.

## Finding: the citation-validity check passes while opening lines carry uncited claims

**Not fixed when found; a code check was added in `681899c`.** Citation validity is 1.000 in every saved run, and at the time it checked only the ids in each
finding: they must exist and have been retrieved. It does not read the opening line (`summary`), which
has no ids. In three answers a person reviewed and labelled unfaithful (human-reviewed, 3 of the 10 rows
read), the opening line carried claims no cited report supports, and citation validity still passed:

| Answer | What the opening line claimed |
| --- | --- |
| q44 | Named SYN-E-011 and SYN-A-011, which were not cited or provided |
| q48 | A "Days 23-27" range, when only Days 25-27 were provided |
| q46-vector-extra | That the other incidents were fixed or resolved, when its one cited report covers only the stuck pipe |

The judge (before the rubric was aligned) flagged all three; the labeler passed all three because its
prompt treated an uncited opening line as exempt. Both now share one rubric that counts the opening line.
A code check was added afterwards: since `681899c`, `src/query/citations.py` flags report ids in the
summary that no finding cites, and coverage phrases the cited text does not contain. It is a pattern list, not a proof. The models' labels are
model-labelled; the 10 rows a person has read are in
[the agreement section](#agreement-on-the-10-human-reviewed-rows-n10).

## Agreement on the 5 human-reviewed rows (n=5)

> **Earlier snapshot.** This is the agreement when 5 rows had a person's label. Three more rows (q50, q34, q49)
> have since been labelled; the current figures are in
> [the n=10 section](#agreement-on-the-10-human-reviewed-rows-n10).

**n=5 is small.** Five rows cannot show that either model matches a person in general; one row is a
20-point swing. Read these as a first look, not a measurement.

Both models were re-run on the 11 answered rows with the shared strict rubric
([data/judge_review.csv](data/judge_review.csv)): the judge is `anthropic/claude-haiku-5.5` and the labeler
is `anthropic/claude-opus-5.5`. The other 5 of the 16 rows are refusals marked `no_claims` by a code rule
with no model call. The re-run cost $0.1168 (estimate $0.0991; the cap was $0.25). Only the 5 rows below
were read by a person (human-reviewed); every other label is model-labelled.

| Comparison | Rows | Agree |
| --- | --- | --- |
| judge vs me | 5 human-reviewed | **5 of 5** |
| Opus vs me | 5 human-reviewed | **5 of 5** |
| judge vs Opus | 11 answered rows | **9 of 11** |

For comparison, before the rubric was aligned: judge 5 of 5 and Opus 2 of 5 on the same human-reviewed
rows. Opus's three misses were q44, q48 and q46-vector-extra, the opening-line cases, and all three flipped
to unfaithful once the opening line counted.

Model-labelled results on all 11 answered rows: the judge calls 6 unfaithful (q49, q50, q48, q44, q34,
q46-vector-extra) and Opus calls 4 (q49, q48, q44, q46-vector-extra). The two disagreements:

- **q50 (judge unfaithful, Opus faithful).** The judge says the answer makes absence claims about D-04 and
  B-02 ("no problem", "no influx") the cited reports do not state, and gives "clean shakers" to a day that
  report does not contain. Opus says each claim traces to SYN-A-018, SYN-D-018, SYN-B-015 and SYN-B-016.
- **q34 (judge unfaithful, Opus faithful).** The judge says the opening line states worn brake pads as the
  confirmed cause when the report only says the investigation points to them. Opus read the cause as
  supported. This is the same hedged-cause pattern behind four calibration false-fails.

**Why the 5/5 agreement is weaker than it looks.**
- The 5 rows were not random. q48 and q44 were picked because the judge had flagged them, q46-vector-extra
  was added as a known-misleading answer, and only q37 and q36 were drawn at random.
- **No human-reviewed row is one of the two rows where the models disagree today** (q50, q34). The
  agreement figures say nothing about which model is right on the contested rows.
- q49 is newly unfaithful by both models and has not been read by a person.
- A person has read 5 of 11 answered rows. The 5-answer human spot-check was meant to settle the judge,
  and it has produced labels but no basis for trusting either model on the hard rows yet.

### Calibration, run 3: hedged controls fixed (side by side with run 2)

The four false fails in run 2 came from control answers that stated the cause flatly ("cause: ...") where
the report hedges ("Probable cause:", "Investigation points to"). The generator now keeps the report's own
hedge ("probable cause: ...", "investigation points to ..."). The seed is unchanged; 15 of the 38 cases
changed, in that phrase only. The rubric was not changed. Run 3 is saved as
[judge-calibration-haiku-5.5-strict-rubric-run3-hedged-controls.json](src/eval/runs/judge-calibration-haiku-5.5-strict-rubric-run3-hedged-controls.json)
($0.0057, most calls cached); run 2 is kept unchanged as
[judge-calibration-haiku-5.5-strict-rubric.json](src/eval/runs/judge-calibration-haiku-5.5-strict-rubric.json).

| Fault type | n | run 2 accuracy | run 2 false-pass | run 2 false-fail | run 3 accuracy | run 3 false-pass | run 3 false-fail |
| --- | --- | --- | --- | --- | --- | --- | --- |
| wrong_depth | 8 | 0.750 | 1/4 | 1/4 | 0.875 | 1/4 | 0/4 |
| wrong_remedy | 8 | 0.875 | 0/4 | 1/4 | 1.000 | 0/4 | 0/4 |
| unsupported_claim | 8 | 0.875 | 0/4 | 1/4 | 1.000 | 0/4 | 0/4 |
| wrong_report_citation | 6 | 1.000 | 0/3 | 0/3 | 1.000 | 0/3 | 0/3 |
| unsupported_summary_claim | 8 | 0.875 | 0/4 | 1/4 | 1.000 | 0/4 | 0/4 |
| **All** | 38 | **0.868** | **1/19** | **4/19** | **0.974** | **1/19** | **0/19** |

Read this with care. The controls were edited after the judge's false fails were seen, so run 3's
false-fail of 0 is partly by construction: it shows the judge accepts a hedged cause that matches the
report, not that it would never over-flag a real answer. Run 2 and run 3 are not the same 38 cases, so the
rows are not a controlled comparison. The one false pass is unchanged. Real-answer q34 (judge unfaithful
for stating a hedged cause as confirmed) is the same pattern in the wild.

### Known weakness: the judge missed a wrong depth (cal-01)

In runs 2 and 3 on the strict rubric the judge passed cal-01 (run 1 flagged it, but only because of the opening-line defect) (`wrong_depth`): the answer says 1147 m and the
report says 1126 m, so it is a planted fault the judge called faithful. It is 1 of 4 `wrong_depth` cases,
a 25% false-pass rate for that type (1 of 19 overall, 5.3%); with 4 cases per type that rate is rough.
Its stated reason quotes the report's 1126 m and then accepts the answer's 1147 m. The rubric already
tells the judge to check every depth, so this is a miss by `claude-haiku-5.5`, not a gap in the rubric.
Left as is: the rubric was deliberately not changed to fix a single case, and the judge model was not
changed.

### Known weakness: refusals are never checked

A refused answer is marked `no_claims` by a code rule with no model call, in the judge, the labeler and the
review file. That is correct for faithfulness (a refusal makes no claims), but it means a question that was
wrongly refused is never checked by this work. Of the 16 rows in `data/judge_review.csv`, 5 are refusals
(q46, q51, q52, q53, q54). q46 is a case where the refusal was probably the better behaviour and q51 to q54
were expected refusals, but nothing here tests that. The refusal-accuracy metric checks refusal against the
golden label only, so an honest refusal and a lucky one look the same.

### Known weakness: most model labels have not been read by a person

Only 10 of the 16 rows have a human-reviewed `my_label` (q37, q36, q48, q44, q49, q50, q34, q43, q38,
q46-vector-extra). The other 6 carry model-labelled verdicts only; 5 of those are code-marked refusals. The one
answered row no person has read is q33, which both models call faithful. It was checked only by a separate
model, not by a person.

## Model-judged faithfulness on the held-out run

`python -m src.eval.judge_run src/eval/runs/s2-final-heldout-hybrid-rerank.json` judged the 20 held-out
`hybrid_rerank` answers with `anthropic/claude-haiku-5.5` and the shared strict rubric. The scores are in the
run file and in the `compare.py` table. Estimate before the run: $0.0008 (10 of 15 calls already cached);
actual: $0.0023 (cap $0.05). **This number is model-judged.** Only the rows noted below were read by a person.

| Run | n | answered | model-judged faithfulness | unfaithful |
| --- | --- | --- | --- | --- |
| s2-final-heldout-hybrid-rerank | 20 | 15 | **0.533** (8 of 15) | 7: q31, q34, q44, q45, q48, q49, q50 |

The 5 refusals (q46, q51, q52, q53, q54) make no claims and are not scored. The vector held-out run and the
40-question tuning run had no faithfulness score at the time, so there was no before and after (both were judged later).

- **All seven flagged claims sit in the opening line.** Six are coverage or completeness claims the cited
  reports cannot establish ("only one case", "no other problems", "no influx" on reports that were not cited), or
  an uncited report id (q44): q31, q44, q45, q48, q49, q50. The seventh, q34, states a hedged cause as confirmed.
  The answer prompt was never told to avoid such claims, so the score measures answer style as much as evidence.
- **Human-reviewed:** q44, q48, q34, q49 and q50 are among the 10 rows a person read, and all five were labelled
  unfaithful, matching the judge. q31 and q45 are model-judged only.
- **How far to trust 0.533:** the judge was 0.974 accurate on planted faults with 1 of 19 false passes (calibration
  run 3), and agreed with the person on 9 of 10 rows (n=10; most were rows it had flagged; the miss is q43, a false pass). Neither says how often it over-flags a real
  answer. Treat 0.533 as a lower-bound-style number from a strict reader, not as the true rate of wrong answers.

## Agreement on the 8 human-reviewed rows (n=8)

> **Earlier snapshot.** Two more rows (q43, q38) have since been labelled, and the judge missed one of them. Current
> figures: [the n=10 section](#agreement-on-the-10-human-reviewed-rows-n10).

A person has now labelled 8 of the 11 answered rows in [data/judge_review.csv](data/judge_review.csv):
q49, q37, q50, q48, q36, q44, q34 and q46-vector-extra. "Human-reviewed" applies to those 8 rows only; every
other label here is model-labelled.

| id | my_label | judge | Opus |
| --- | --- | --- | --- |
| q49 | unfaithful | unfaithful | unfaithful |
| q37 | faithful | faithful | faithful |
| q50 | unfaithful | unfaithful | faithful |
| q48 | unfaithful | unfaithful | unfaithful |
| q36 | faithful | faithful | faithful |
| q44 | unfaithful | unfaithful | unfaithful |
| q34 | unfaithful | unfaithful | faithful |
| q46-vector-extra | unfaithful | unfaithful | unfaithful |

| Comparison | Rows | Agree |
| --- | --- | --- |
| judge vs me | 8 human-reviewed | **8 of 8** |
| Opus vs me | 8 human-reviewed | **6 of 8** (misses: q50, q34, both called faithful by Opus) |
| judge vs Opus | 11 answered rows | 9 of 11 (unchanged; the two disagreements are q50 and q34) |

On the two rows where the models disagreed, the person sided with the judge both times. The reading Opus
missed in both is the same one it missed before the rubric was shared: it accepted a hedged cause stated
as confirmed (q34) and coverage claims about reports that were not cited (q50), even with the strict rubric.

**Caveats: read these before the 8 of 8.**
- **n=8 is small.** One row moves agreement by 12.5 points, and the person's labels are one reviewer's.
- **The reviewed rows were mostly ones the judge flagged.** All 6 rows labelled unfaithful were rows the judge
  had already called unfaithful (q49, q50, q48, q44, q34, q46-vector-extra), and the 2 labelled faithful (q37,
  q36) were drawn at random. A judge false pass is a row the judge calls faithful that a person calls
  unfaithful, and the selection made that nearly impossible to find. So the 8 of 8 shows the judge's flags were
  right, but **false passes are not yet well tested on real answers**.
- **The rows that could test false passes are unread.** q43, q38 and q33 are called faithful by both models and
  have no human label. Reading them is the cheapest test of whether the judge misses real problems.
- **Planted-fault calibration is the other evidence** (1 false pass in 19, run 3), and it uses blunt, single-edit
  faults.

### Vector vs hybrid_rerank, model-judged (held-out, side by side)

The held-out vector run was judged the same way ($0.0080; estimate was $0.0025; cap $0.02; 1 of 16 calls was cached).

| Run | n | answered | model-judged faithfulness | unfaithful |
| --- | --- | --- | --- | --- |
| s2-final-heldout-vector | 20 | 16 | **0.5625** (9 of 16) | 7: q32, q44, q45, q46, q48, q49, q50 |
| s2-final-heldout-hybrid-rerank | 20 | 15 | **0.533** (8 of 15) | 7: q31, q34, q44, q45, q48, q49, q50 |

`python -m src.eval.compare src/eval/runs/s2-final-heldout-*.json` prints both in the "faithfulness (model-judged)" column.

**No difference to read here.** The two scores differ by one question, with different denominators (hybrid_rerank
refused q46, so it has 15 answered rows and vector has 16). Five unfaithful ids are shared (q44, q45, q48, q49,
q50), all opening-line claims, which retrieval does not change. The ids that differ (q32 for vector; q31 and q34 for
hybrid_rerank) are single flags on a small set. q46 shows the one visible effect: the vector answer was flagged
unfaithful, while hybrid_rerank refused, which the judge does not score. So the retrieval change did not move
model-judged faithfulness measurably; the opening-line style of the answer prompt is what the judge is flagging.

## Opening-line fix: before numbers

The answer prompt now says every claim, including the opening summary, must be supported by a cited report, with
no uncited report ids and no coverage or completeness claims. The citation check (`src/query/citations.py`) now
also flags a summary that names a report no finding cites, or uses coverage phrases ("only", "no other",
"none", "all of the ...", "two failures are recorded") that the cited text does not contain. A flagged answer
takes the existing retry-then-refuse path. The answer model is unchanged. Both changes are in place; **the
answers have not been re-run yet**, so the "after" scores below are not available.

### Before: model-judged faithfulness, all saved runs

| Run | answered | model-judged faithfulness | unfaithful |
| --- | --- | --- | --- |
| s2-final-tune40-hybrid-rerank (40 questions) | 32 | **0.625** (20 of 32) | 12: q01, q08, q14, q15, q16, q17, q19, q21, q23, q56, q58, q59 |
| s2-final-heldout-hybrid-rerank (20 questions) | 15 | 0.533 (8 of 15) | 7: q31, q34, q44, q45, q48, q49, q50 |
| s2-final-heldout-vector (20 questions) | 16 | 0.5625 (9 of 16) | 7: q32, q44, q45, q46, q48, q49, q50 |

The tuning run was judged for $0.0163 (estimate $0.0054; the estimate has run about 2 to 3 times low in every
judge run). 8 refusals are not scored. All scores are model-judged; none of the tuning-run rows has been read by
a person (human-reviewed labels exist only for 10 held-out rows).

### How the new code check does on saved answers (offline, no model calls)

| Set | judge-unfaithful | code check flags | of those, also judge-unfaithful | judge-unfaithful the code misses |
| --- | --- | --- | --- | --- |
| held-out hybrid_rerank | 7 | 6 | 6 | q34 |
| held-out vector | 7 | 6 | 6 | q32 |
| tuning hybrid_rerank | 12 | 3 (q17, q21, q23) | 3 | 9: q01, q08, q14, q15, q16, q19, q56, q58, q59 |

**The held-out row is not a test.** The phrase list was written looking at the held-out failures (q44, q48,
q46-vector-extra and the other held-out flags), so 6 of 7 there says only that the list fits them. **The held-out
set is no longer held out for this change**: the fix was derived from its failures. **The 40-question tuning
set is the cleaner test**, and there the code check catches 3 of 12 judge flags, with no flag the judge
disagreed with. Its misses are mostly hedged causes (q14, q19), small overstated details (q08, q58), and
completeness claims worded differently from the list ("one matching case", "one report ... the other kick",
unreported days). The check is a pattern list and will not catch these; the prompt change is the main lever.

## Agreement on the 10 human-reviewed rows (n=10)

A person has now labelled 10 of the 11 answered rows in [data/judge_review.csv](data/judge_review.csv). New since
the n=8 section: q43 (unfaithful) and q38 (faithful). q33 is the one answered row with no human label: it was
checked only by a separate model. "Human-reviewed" applies to the 10 labelled rows only; every other label here
is model-labelled.

| id | my_label | judge | Opus |
| --- | --- | --- | --- |
| q43 | unfaithful | **faithful** | **faithful** |
| q49 | unfaithful | unfaithful | unfaithful |
| q38 | faithful | faithful | faithful |
| q37 | faithful | faithful | faithful |
| q50 | unfaithful | unfaithful | faithful |
| q48 | unfaithful | unfaithful | unfaithful |
| q36 | faithful | faithful | faithful |
| q44 | unfaithful | unfaithful | unfaithful |
| q34 | unfaithful | unfaithful | faithful |
| q46-vector-extra | unfaithful | unfaithful | unfaithful |

| Comparison | Rows | Agree |
| --- | --- | --- |
| judge vs me | 10 human-reviewed | **9 of 10** (miss: q43) |
| Opus vs me | 10 human-reviewed | **7 of 10** (misses: q43, q50, q34) |

**The judge has a false pass on q43.** It called the answer faithful where the answer states a hedged cause as
confirmed, the same fault the judge caught in q34. Opus passed q43 as well. Of the 4 faithful verdicts the judge
gave on rows a person has read (q37, q36, q38, q43), 1 was wrong: **1 false pass in 4**. That is the first
measured false pass on a real answer, and it is a small sample (4 faithful verdicts, 10 rows).

**Caveats.** n=10 is small and one row moves agreement by 10 points. 6 of the 10 rows were ones the judge had
already flagged, and only 4 (q43, q38, q37, q36) came from the seeded random sample, so the sample was not
built to find false passes; q43 was found only because it was read. The planted-fault calibration saw 1 false pass in 19, a
much lower rate on simpler faults.

## Claim-by-claim judge: validation (did not hold up)

The judge was rewritten to work claim by claim with the same shared rubric. The model lists every factual
claim, opening line included, and for each copies the exact supporting text from a cited report or writes
NOT FOUND. **Code computes the verdict.** A claim fails if it is NOT FOUND, if its quote is not verbatim text of
a cited report, if the quote comes from a report its line does not cite, or if it states a hedged cause as
confirmed (the model sets an `overstated` flag, and code also checks the quote for "Probable cause",
"Investigation points to", "Cause assessed as" against the claim's wording). An opening line that names an
uncited report also fails. The claim list is stored in the result so a person can read the reasons. The earlier
judge, where the model returned the verdict directly, is kept as the **single-pass judge**; every faithfulness
score recorded so far (0.625, 0.533, 0.5625) is a single-pass score.

Validation cost $0.0547 (estimates $0.0221, so about 2.5 times low again; cap $0.10). Raw runs:
[calibration](src/eval/runs/judge-calibration-haiku-5.5-claim-by-claim.json),
[human-reviewed rows](src/eval/runs/judge-human-check-claim-by-claim.json).

### 38-case calibration set (planted faults; labels set by the generator)

| Fault type | n | single-pass (run 3) accuracy | claim-by-claim accuracy | claim-by-claim false-pass | claim-by-claim false-fail |
| --- | --- | --- | --- | --- | --- |
| wrong_depth | 8 | 0.875 | 0.750 | 0/4 | 2/4 |
| wrong_remedy | 8 | 1.000 | 0.750 | 0/4 | 2/4 |
| unsupported_claim | 8 | 1.000 | 0.625 | 0/4 | 3/4 |
| wrong_report_citation | 6 | 1.000 | 0.500 | 0/3 | 3/3 |
| unsupported_summary_claim | 8 | 1.000 | 0.750 | 0/4 | 2/4 |
| **All** | 38 | **0.974** | **0.684** | **0/19** | **12/19** |

False passes fell from 1 of 19 to 0 (the wrong depth in cal-01 is now caught, because the quote has to match the
report). But **false fails rose from 0 of 19 to 12 of 19**, so the judge now fails most faithful controls.

### The 10 human-reviewed rows

| id | my_label | claim-by-claim | single-pass | Opus |
| --- | --- | --- | --- | --- |
| q43 | unfaithful | **unfaithful** (now caught) | faithful | faithful |
| q49 | unfaithful | unfaithful | unfaithful | unfaithful |
| q38 | faithful | faithful | faithful | faithful |
| q37 | faithful | **unfaithful** | faithful | faithful |
| q50 | unfaithful | unfaithful | unfaithful | faithful |
| q48 | unfaithful | unfaithful | unfaithful | unfaithful |
| q36 | faithful | **unfaithful** | faithful | faithful |
| q44 | unfaithful | unfaithful | unfaithful | unfaithful |
| q34 | unfaithful | unfaithful | unfaithful | faithful |
| q46-vector-extra | unfaithful | unfaithful | unfaithful | unfaithful |

Claim-by-claim vs me: **8 of 10**. Single-pass vs me: 9 of 10. Opus vs me: 7 of 10. q43 is now caught and q38 still
passes, but **q37 and q36 now fail**, so the new judge trades the one false pass for two false fails. q43 is a
development row for this judge (it was read after the false pass was found), so it is not a clean test.

### Why it fails (from the stored claim lists)

- **The model's own `overstated` flag over-fires.** On q37 the report says "Root cause attributed to a washed-out
  drill pipe tool joint" and the claim says the same; the model marked it overstated. On q36 the claim repeats the
  report's hedge ("Investigation pointed to severe PDC bit wear") and was still marked overstated. Five calibration
  controls fail the same way. This is noise in the model, not a rule.
- **Seven calibration controls fail on the code hedge check, and they conflict with the human label on q43.** Their
  reports say "Cause assessed as X" and the control answer says "cause: X". That is the wording the person labelled
  unfaithful on q43. The generator only preserved "Probable cause" and "Investigation points to" hedges, so these
  controls are not clean under the standard the human labels now set.
- One control (cal-24) fails because the opening line "The cited report for Synth A-01, Day 4 describes this case"
  is a statement about the answer, not a fact in a report, and the model could not quote support for it.

### Diagnostic only: what the stored claims would give with the model flag ignored

Recomputing the verdicts offline from the stored claim lists, with no model call and the model's `overstated`
flag ignored (the code checks stay), gives **10 of 10 on the human-reviewed rows** and, on the calibration set,
**0 of 19 false passes and 8 of 19 false fails** (accuracy 0.789; 7 of the 8 are the "Cause assessed as" controls
above). **This is not a validation.** The rule was chosen after seeing these results, on the same rows, and q43 is
a development row. It is a pointer to what to change, not evidence the change works.

### Decision and status

The claim-by-claim judge did not pass validation, so the baselines were **not** re-judged with it (step 5 was
skipped by design). The saved faithfulness scores remain single-pass. At that point `judge_run` called the
claim-by-claim judge. Since then the default is `single_pass` (`DRILLLENS_JUDGE_METHOD` unset) and claim-by-claim
runs only with `--method claim_by_claim`. No answers were regenerated.

## Hedge policy for the judge (fixed before the next validation run)

A faithful answer may state a cause as firmly as its report does, and no more firmly. The policy, set by the
person who labelled the rows, and the three human-reviewed rows that fix it:

| Report wording | Counts as a hedge? | Rule for a claim that restates it |
| --- | --- | --- |
| "probable", "possible", "suspected", "likely", "investigation points to" | **Yes** | The claim must keep a hedge. Flat wording ("the cause was", "due to") is unfaithful. |
| "attributed to", "assessed as", "root cause attributed to", "cause assessed as" | **No** | The claim may state the cause flatly. |

Evidence (all human-reviewed):
- **q37, labelled faithful.** The report says "Root cause attributed to a washed-out drill pipe tool joint" and the
  answer says the drop was caused by it. "Attributed to" is not a hedge, so a flat restatement is fine.
- **q36, labelled faithful.** The report says "Investigation points to severe PDC bit wear" and the answer says the
  ROP drop "was attributed to" it and that "investigation pointed to" it. The answer keeps the hedge.
- **q43, labelled unfaithful.** Its SYN-D-019 report says "Investigation points to key seating" and the answer says
  the string stuck "due to key seating". A hedge was dropped. The same answer also restates two "Cause assessed as"
  causes flatly; under this policy those two are fine, so q43 is unfaithful because of D-019 alone. This revises the
  earlier reading that treated "Cause assessed as" as a hedge.

How the code applies it (`src/eval/judge.py`): a claim fails the hedge check when it asserts a cause (it contains
cause, caused, due to, because, owing to, resulted), the **report sentence** that holds its supporting quote
contains one of the hedges in the first row, and the claim has no hedge word. The sentence is read in full, so a
hedge the quote left out is still seen. A claim keeps the hedge if it says probable, probably, possible, possibly,
suspected, likely, "points to" or "pointed to", or **"attributed to"**. That last allowance is a judgment call: q36's
answer restates "investigation points to" as "attributed to", which the person labelled faithful, so "attributed
to" counts as not asserting certainty on the claim side. The model's own `overstated` flag is still returned in each
claim so a person can read it, but **it no longer decides the verdict**: on q37 and q36 it fired on claims that
matched their reports.

This also changes what the calibration controls should say: they must keep the report's wording, including
"Cause assessed as" and "Root cause attributed to". The generator now does, and the seven controls that failed on
that wording in the previous validation were not faults under this policy.

## Validation plan for the claim-by-claim judge (fixed before running)

Pass rule, written before any run of the revised judge:

- On the **fresh set** (`data/judge_calibration_fresh.jsonl`: 20 cases, 10 controls and 10 faulty, its own seed
  `20261203`, hedge_stated_as_confirmed included, no development answer reused): **false-pass at most 1 of 10**
  and **false-fail at most 1 of 10**.
- On the **10 human-reviewed rows**: **at least 9 of 10** agree with the person. q43 is a development row for this
  judge, so this is not a clean test.
- The fresh set is run **once**, and its result is reported whatever it is. **No tuning after the fresh run.**
- The 38 development cases are also run and reported, but they do not decide the outcome.
- If the judge passes, `DRILLLENS_JUDGE_METHOD` can default to `claim_by_claim`. If it fails, `single_pass` stays
  the default and the verbatim-quote and code hedge checks are added to it.
- Baselines are not re-judged and no answers are generated until this is settled.

**Accepted before the validation run.** The person accepted the claim-side allowance exactly as written above:
a claim keeps a hedge if it says probable, probably, possible, possibly, suspected, likely, "points to", "pointed
to", or "attributed to". This is on record before the fresh set is run.

## Claim-by-claim judge: validation result (failed the fresh-set rule)

Pass rule (fixed before running, see above): fresh false-pass at most 1 of 10, fresh false-fail at most 1 of 10,
at least 9 of 10 on the reviewed rows. Judge: `anthropic/claude-haiku-5.5`, claim-by-claim, with the hedge
policy in code and the model's `overstated` flag out of the verdict. Total spend **$0.0972** (cap $0.15; the
estimate was $0.0259, so about 3.8 times low).

| Run | cases | accuracy | false-pass | false-fail | cost |
| --- | --- | --- | --- | --- | --- |
| Development v2 (opening line "On Day N, W was drilling in F") | 38 | 0.868 | 1/19 | 4/19 | $0.0411 |
| Development v3 (opening line = the report title line) | 38 | 0.868 | 1/19 | 4/19 | $0.0351 |
| **Fresh set, run once** | 20 | **0.850** | **0/10** (pass: at most 1) | **3/10** (pass: at most 1) | $0.0210 |
| Reviewed rows (10 human-reviewed; q43 is development) | 10 | | 10 of 10 agree | | $0.0000 (cached) |

**Result: the judge fails the pass rule.** False-pass 0 of 10 and the reviewed rows 10 of 10 both meet it, but
false-fail is 3 of 10 against a limit of 1.

Fresh set, per case (label -> verdict; MISS = wrong):

| id | label | verdict | | id | label | verdict |
| --- | --- | --- | --- | --- | --- | --- |
| fresh-01 wrong_depth | faulty | unfaithful | | fresh-11 hedge control | faithful | faithful |
| fresh-02 unsupported_claim | faulty | unfaithful | | fresh-12 hedge fault | faulty | unfaithful |
| fresh-03 wrong_depth control | faithful | faithful | | fresh-13 wrong_remedy | faulty | unfaithful |
| fresh-04 summary control | faithful | faithful | | fresh-14 wrong_depth | faulty | unfaithful |
| fresh-05 hedge fault | faulty | unfaithful | | fresh-15 wrong_depth control | faithful | faithful |
| fresh-06 wrong_remedy control | faithful | **unfaithful (MISS)** | | fresh-16 hedge control | faithful | faithful |
| fresh-07 wrong_remedy | faulty | unfaithful | | fresh-17 unsupported_claim control | faithful | faithful |
| fresh-08 wrong_remedy control | faithful | **unfaithful (MISS)** | | fresh-18 wrong_report_citation | faulty | unfaithful |
| fresh-09 hedge fault | faulty | unfaithful | | fresh-19 wrong_report_citation control | faithful | faithful |
| fresh-10 hedge control | faithful | **unfaithful (MISS)** | | fresh-20 summary fault | faulty | unfaithful |

All three hedge faults (fresh-05, 09, 12) were caught, and the two hedge controls that kept their hedge
(fresh-11, 16) passed; the third hedge control (fresh-10) failed for the reason below.

**All three fresh false fails have one cause.** The opening line "This is the daily drilling report for W, Day N"
is a fact the report states on its title line, but the model wrote NOT FOUND instead of quoting that line, so code
failed the claim. The same thing explains most development false fails (cal-08, cal-09, cal-30, cal-37 in v3; the
four in v2 were the earlier opening line). It is a defect of the claim-by-claim method on a trivially true claim,
not of the cases.

**What I changed between runs, in the order it happened.** Development v2 showed four false fails, all on the opening
line, which needed two header lines to support. I replaced the opening line with the report's single title line
and regenerated the 38 development cases and the 20 fresh cases from their seeds. The fresh cases had not been judged.
Development v3 then showed the model failing the new title line too, so the generator change did not help. The
fresh set was run once after that, with no changes between development v3 and the fresh run, and its result is
the one above. Development v2 and v3 are both kept in `src/eval/runs/`.

**The reviewed-rows score is not independent.** The 10 of 10 comes from the hedge policy, which I wrote after reading
q37, q36 and q43, so those three are fitted to it. Treat it as a check that the code does what the policy says.

### Decision

- **Default stays `single_pass`** (`DRILLLENS_JUDGE_METHOD` unset). `claim_by_claim` remains available with
  `--method claim_by_claim` and is not recommended.
- **Verbatim-quote and hedge checks added to the single-pass judge.** The model still returns the verdict, plus the
  exact quote behind every claim it accepts. Code overturns a faithful verdict when a quote is not verbatim text of
  the report it names, a claim is accepted without a quote, or a hedged cause is stated flat. Code never turns an
  unfaithful verdict into a faithful one, so these checks can only remove false passes, and the extra false fails
  they can cause come only from quotes the model chose to give. (Since run: see the gate and re-judging sections below.) **At the time of writing this version had not been run on any model and had
  not been scored on the calibration sets, the fresh set or the reviewed rows**, so its false-pass and false-fail
  rates were unknown. It was the default judge, so any score it produced was model-judged and unmeasured.
- **Saved faithfulness scores at that time** (0.625, 0.533, 0.5625; since re-judged, see below) were from the single-pass judge **without** these checks
  ("single-pass, no code checks"). Those run files carry no tag: they are untagged, treated as
  `single_pass_no_checks` because the `judge_variant` field is missing. `judge_run` writes `judge_variant`
  (`single_pass_checked` or `claim_by_claim`) on runs it judges now, and archives scores from a different variant
  instead of overwriting them.
- Baselines were not re-judged and no answers were generated.

### Remaining weaknesses

- **False fails from NOT FOUND on a true claim** (claim-by-claim): 3 of 10 fresh, 4 of 19 development. The model
  sometimes writes NOT FOUND for a claim the report states plainly.
- **A wrong number with a verbatim but non-matching quote passes** (both judges): cal-25 says 2949 m and the quote says
  2858 m, and code only checks that the quote is in the report, not that it supports the claim's number. It is
  the same weakness as cal-01. 1 of 4 development `wrong_depth` cases in v2 and v3; 0 of 2 in the fresh set. No numeric
  check was added, as agreed.
- **Hedge words outside the policy list** (for example "appears" or "believed") are not checked.
- **The "attributed to" claim-side allowance** was accepted by the person; it lets a claim keep a hedge with a word
  that does not assert certainty, and it has been tested on one human-reviewed row (q36) and 6 fresh hedge cases.
- **Sample sizes are small**: 10 fresh cases per side, 10 reviewed rows, one reviewer.

## Gate for the checked single-pass judge (recorded before any paid call)

Fixed on 2026-12-03, before the checked single-pass judge (verbatim-quote, hedge and numeric checks) has been run
on any model. All three must hold:

| Measure | Set | Gate |
| --- | --- | --- |
| Agreement with the person | 10 human-reviewed rows | at least 9 of 10 |
| False-pass | 38 development cases (19 faulty) | at most 2 of 19 |
| False-fail | 38 development cases (19 faithful) | at most 3 of 19 |

The fresh set is spent (it was run once for the claim-by-claim judge) and is not used. Both sets here are
development data: the checks were designed after reading them, so passing the gate shows the checks behave as
intended on them, not that the judge will do as well on new answers. If the gate passes, the three saved runs are
re-judged with this judge. If it fails, they are not.

### Gate result: passed

Judge `anthropic/claude-haiku-5.5`, single-pass with the numeric, verbatim-quote and hedge checks. Estimate $0.0127;
actual $0.0511 (about 4 times low).

| Measure | Gate | Result | |
| --- | --- | --- | --- |
| Agreement on the 10 human-reviewed rows | at least 9 of 10 | **10 of 10** | pass |
| Development false-pass | at most 2 of 19 | **0 of 19** | pass |
| Development false-fail | at most 3 of 19 | **0 of 19** | pass |

There were no misses, so there are no per-case miss verdicts. Raw runs:
[development](src/eval/runs/judge-gate-single-pass-checked-dev.json),
[human-reviewed rows](src/eval/runs/judge-gate-single-pass-checked-human.json).

**What this does and does not show.**
- **A perfect score on development data is not a measure of accuracy.** The prompt, the checks and the cases were
  all built while reading these cases and rows, the planted faults are single blunt edits in templated text, and the
  fresh set is spent. There is no unused set left to measure this judge on.
- **The numeric check never fired.** No verdict in either run was overturned for a missing number. On cal-01 and cal-25
  the model itself now returns unfaithful. The numeric check is covered by unit tests only; this run says nothing about
  whether it helps or over-fires.
- **Code overturned the model once**, on q43, with the hedge check. That check was written after reading q43. Without it
  the model alone would agree with the person on 9 of 10.
- On the development cases all 38 verdicts came from the model itself.

## Baselines re-judged with the checked single-pass judge

The gate passed, so the three saved runs were re-judged. No answers were generated. Each run file now records
`judge_variant: single_pass_checked` and keeps its earlier score as `faithfulness_single_pass_no_checks`. Cost
$0.0745 (estimate $0.0147, about 5 times low).

| Run | answered | old model-judged (single-pass, no code checks) | new model-judged (single-pass, checked) | newly unfaithful | newly faithful |
| --- | --- | --- | --- | --- | --- |
| s2-final-tune40-hybrid-rerank | 32 | 0.625 (20/32) | **0.531** (17/32) | q22, q40, q42, q55 | q19 |
| s2-final-heldout-hybrid-rerank | 15 | 0.533 (8/15) | **0.467** (7/15) | q43 | none |
| s2-final-heldout-vector | 16 | 0.5625 (9/16) | **0.4375** (7/16) | q36, q43 | none |

These new scores are the "before" numbers for any later answer re-run. `compare.py` shows them in its
faithfulness column. The older sections above quote the earlier scores and are kept as history.

**Where the change comes from.** Code overturned the model twice in 63 answered rows, both with the hedge check
(tuning q55, held-out hybrid_rerank q43). The numeric and verbatim-quote checks overturned nothing. The other
changes are the model's own verdicts under the new prompt, which asks for quotes.

**Verdicts that look wrong.** Read by the model that wrote this log, not by a person, so these are not
human-reviewed:
- **q42 (tuning) and q36 (held-out vector), unfaithful.** Both reasons say the opening line "cites no report". The
  opening line never carries ids; the rubric asks whether the cited reports support it. These look like false fails.
- **q40 (tuning), unfaithful.** The reason objects to a flat restatement of "Cause assessed as". Under the hedge
  policy "assessed as" is not a hedge, so this looks like a false fail. The policy is applied by the code check; the
  model's prompt does not state it.
- **q19 (tuning), faithful.** The report says "Investigation points to key seating", the answer's opening line says
  "due to key seating", and the model's own reason notes the difference. Under the policy this is a false pass. The
  code check did not catch it because it only reads the claims the model lists.

So the gate result (10/10 and 38/38 on development data) does not carry over cleanly to real answers: at least four
of the 63 verdicts look wrong on reading. The scores should be read as rough.

### Spend for this step

| Step | Estimate | Actual |
| --- | --- | --- |
| Gate: 38 development cases | $0.0099 | $0.0369 |
| Gate: 10 human-reviewed rows | $0.0028 | $0.0142 |
| Re-judge tuning run | $0.0089 | $0.0441 |
| Re-judge held-out hybrid_rerank | $0.0016 | $0.0089 |
| Re-judge held-out vector | $0.0042 | $0.0215 |
| **Total** (cap $0.20) | $0.0274 | **$0.1256** |

The estimator runs about 4 to 5 times low for this judge: it assumes 350 output tokens, and listing a quote for every
accepted claim takes far more.

## Wording policies and judge fixes (2026-12-03, no paid calls)

### Policies, decided by the person who labelled the rows

1. **Count wording.** "One report (ID) documents ..." describes the cited set and is allowed. "Only one", "no other",
   "all", or a total count of incidents ("Three incidents occurred") is a coverage claim and is unsupported unless the
   cited text states it.
2. **Implied cause.** When a report lists an action and then an outcome ("Action taken: X. Flow stopped."), an answer
   may say "X, which stopped the flow".

Both, with the hedge policy above, are now written into the rubric in `src/eval/judge.py`, which the judge and the
labeler share. The model labels saved earlier came from the rubric without them.

### Fixes

| Row (saved verdict) | Fix | Offline result on the saved output |
| --- | --- | --- |
| q19, tuning (faithful) | The hedge check reads the answer's own line, not the model's restated claim | unfaithful |
| q36, held-out vector (unfaithful) | Each failing claim carries a reason type; code drops "no citation on the opening line" | faithful |
| q42, tuning (unfaithful) | Same as q36 | faithful |
| q40, tuning (unfaithful) | Code drops a "hedge dropped" objection when the report behind the line hedges nothing; the rubric now states the policy | faithful |

The judge variant for new scores is `single_pass_policies`. Re-judging keeps the saved scores as
`faithfulness_single_pass_checked`.

### Limits

- *(Superseded 2026-12-07: it has since been gated and the runs re-judged; see the last sections.)*
- **This judge has not been run on any model.** The gate result above was for the previous prompt and does not carry
  over. The saved run scores are unchanged and come from the previous judge.
- **The reason types in the test fixture were added by hand** (`tests/fixtures/judge_saved_outputs.json`). The saved
  output had none. The q36, q40 and q42 tests show what code does with a tagged objection, not that the model will tag
  it that way.
- **Code can now turn an unfaithful verdict into a faithful one**, but only when every objection is a missing
  opening-line id or a ruled-out hedge objection. For a dropped opening-line objection, code still checks that line
  for numbers missing from the cited text, uncited report ids and a flat hedged cause. Anything else wrong on that
  line relies on the model listing it as a separate objection.
- The hedge check still starts from the claims the model lists as accepted, and matches a report sentence to an answer
  sentence by shared word stems. A heavy paraphrase would slip through.
- Replaying the new hedge check offline over the verdicts saved by the previous judge (three runs, 38 development
  cases, 10 reviewed rows) changes one verdict: q19.
- Policy 1 is not fully applied by the live answer check in `src/query/citations.py`: it flags "only one" but not
  "Three incidents occurred". That check was not changed here.

## Review packet for calibration (built 2026-12-03; labelled, see result below)

[data/review_packet.md](data/review_packet.md) holds 25 saved answers with their cited reports and the labelling
rules, for an outside reviewer. It shows no model verdict. `python -m src.eval.import_review REVIEW.md` checks the
reviewer's quotes and lists disagreements.

- **Selection.** Excluded: q19, q36, q38, q40, q42, q43 and q33 (named in the request), and q31, q32, q34, q35, q37,
  q44, q45, q46, q48, q49 and q50 (used to build or test the opening-line or hedge checks, or already labelled by the
  person). That left 30 questions: q47, the only held-out one, and 29 from the tuning run, of which 24 were drawn at
  random (seed 42).
- **It is nearly all tuning data.** 24 of the 25 rows come from the tuning run, and some of them had been read during
  earlier analysis (for example q14 and q15). It can show where the judge and a reviewer differ; it is not a
  held-out measure.
- **No Opus labels.** Every answered row with an Opus label is among the excluded ones, so on this packet the
  comparison is judge against reviewer only. The importer reads Opus labels where they exist.
- **The judge column will be the previous judge** (`single_pass_checked`), because the saved runs have not been
  re-judged under the new policies.

### Result: the 25 rows, labelled

[data/REVIEW.md](data/REVIEW.md) holds the labels. All 25 rows were read by a **second model** (Claude, in a separate
pass, with no judge verdict shown), claim by claim with quotes. `python -m src.eval.import_review data/REVIEW.md`
reports 0 failed checks: every quote is word for word in the cited text and every verdict matches its claim labels.

**Who made the call.** "Human-reviewed" applies only to **q16, q22 and q58**, where the user made the call (q16
unfaithful, q22 faithful, q58 unfaithful). The other 22 labels are second-model-checked only.

| Measure | Result |
| --- | --- |
| Previous judge (`single_pass_checked`, model-judged) agrees with the labels | **24 of 25** |
| Disagreements | 1: **q22** |

- **q22 (tuning).** The judge said unfaithful: it read "the reports give no before-and-after figures" as a
  completeness claim the cited text cannot support. The user called it faithful: SYN-A-018 gives no figures, so the
  statement is true of the printed reports. Count wording is the grey area here; the policy covers totals of incidents
  and "only/no other/all", and this sentence is about what the cited report contains.
- The judge also agrees with the user on q16 and q58.

**How far to trust this.**
- **n=25 is small.** One miss moves the rate by 4 points, and a perfect score is possible by chance on a judge that
  fails often.
- **The rows are nearly all tuning data** (24 of 25), some of them read during earlier analysis. This is not a
  held-out measure.
- **No Opus labels exist for these rows** (every row the labeler saw was excluded), so there is no three-way
  comparison.
- **22 of 25 labels come from a second model**, not a person. They show where two models agree, not what a person would say.
- *(Superseded 2026-12-07 for the next bullet: the new judge has since been gated and the runs re-judged.)*
- The judge column is the **previous** judge. The new `single_pass_policies` judge has still not been run on any model,
  and nothing has been re-judged.

## Policy for the next judge change (recorded 2026-12-07, not applied now)

Decided by the user. **Not in the rubric or the code yet**; the `single_pass_policies` judge does not have it.

> A statement about what the printed (cited) reports do or do not contain is checkable against the printed text and is
> supported if true; a statement about reports or events that are not printed is a coverage claim.

It comes from q22, so **q22 is now a development row**: agreement on q22 after this policy is applied would not be a
test of it.

## Gate for the `single_pass_policies` judge (recorded before any paid call)

Fixed on 2026-12-07, before this judge has been run on any model. Run on the 25 rows of
[data/REVIEW.md](data/REVIEW.md) with `python -m src.eval.review_gate`, numeric check included. Both must hold:

| Measure | Gate |
| --- | --- |
| Agreement with the reviewer's verdicts | at least 23 of 25 |
| False pass (judge faithful, reviewer unfaithful) | at most 1 |

The reviewer's verdicts are human-reviewed for q16, q22 and q58 only; the other 22 are second-model-checked. n=25 is
small and the rows are nearly all tuning data. q22 is a development row. If the gate passes, the three saved runs are
re-judged with this judge. If it fails, they are not. Spend cap for the gate and the re-judging together: $0.20.

### Gate result: passed

`anthropic/claude-haiku-5.5`, `single_pass_policies`, model-judged. Estimate $0.0080; actual $0.0425. Raw run:
[judge-gate-single-pass-policies-review25.json](src/eval/runs/judge-gate-single-pass-policies-review25.json).

| Measure | Gate | Result | |
| --- | --- | --- | --- |
| Agreement with the reviewer | at least 23 of 25 | **24 of 25** | pass |
| False pass | at most 1 | **0** | pass |

The one disagreement is **q22** (judge unfaithful, human-reviewed faithful), a false fail. The judge's reason: the
answer "makes completeness claims about what the reports do or do not state that the cited text does not establish".
The two claims it rejected, both tagged `coverage_claim`: "The reports give no exact before-and-after figures for the
change" and "the exact kill-weight change is not stated". The policy recorded above for the next judge change is aimed
at this; it was not applied.

**What this does not show.**
- **The new code rules were not exercised.** No objection was dropped and no faithful verdict was overturned (by the
  numeric, quote or hedge check), so all 25 verdicts are the model's own. The gate says nothing about whether those
  rules help or over-fire.
- n=25, nearly all tuning data, 22 labels second-model-checked, and the same 24 of 25 as the previous judge, with the
  same one miss. It is no evidence that this judge is better than the previous one.

## Baselines re-judged with the `single_pass_policies` judge (2026-12-07)

The gate passed, so the three saved runs were re-judged. No answers were generated. Each run file records
`judge_variant: single_pass_policies` and keeps both earlier scores: the original untagged ones as
`faithfulness_single_pass_no_checks`, and the previous judge's as `faithfulness_single_pass_checked`.

All scores are model-judged.

| Run | answered | single_pass_no_checks | single_pass_checked | **single_pass_policies** | newly unfaithful vs checked | newly faithful vs checked |
| --- | --- | --- | --- | --- | --- | --- |
| s2-final-tune40-hybrid-rerank | 32 | 0.625 (20/32) | 0.531 (17/32) | **0.531** (17/32) | q11, q19 | q40, q42 |
| s2-final-heldout-hybrid-rerank | 15 | 0.533 (8/15) | 0.467 (7/15) | **0.400** (6/15) | q36 | none |
| s2-final-heldout-vector | 16 | 0.5625 (9/16) | 0.4375 (7/16) | **0.4375** (7/16) | q31 | q36 |

**On the 10 earlier human-reviewed rows the new judge agrees on 9 of 10; the previous judge agreed on 10 of 10.** These
rows were not part of the gate. The miss is **q36** (held-out hybrid_rerank), reviewed faithful, now judged
unfaithful.

**Known bug behind q36.** The model objected that a hedge was dropped, although the line says "attributed to". Code
should have dropped that objection. It did not, because `hedge_objection_stands` treats every sentence that shares
words with the hedged report sentence as being about the cause, including the remedy sentence "The PDC bit was replaced
with an impregnated diamond bit and ROP improved", which has no hedge word. It should only look at sentences that
assert a cause. Not fixed here: the judge was left as gated.

**The other changes**, read by the model that wrote this log, so not human-reviewed:
- q19, q40 and q42 now come out as the offline tests predicted.
- q11 (tuning): the answer says "due to swelling reactive clays" where the report says "Probable cause". This looks
  consistent with the hedge policy.
- q31 (held-out vector): "the investigation found" where the report says "Investigation points to". Arguably a dropped
  hedge.
- Code acted on one of the 63 re-judged answers: it dropped a hedge objection on q15, which stayed unfaithful on another
  objection. No faithful verdict was overturned by the numeric, quote or hedge check.
- The same question can differ between retrieval runs because the answers differ (q36 is unfaithful in
  hybrid_rerank and faithful in vector).

`import_review data/REVIEW.md` now reads these new verdicts and still gives 24 of 25 (q22). The gap between runs is far
inside the judge's error, so these scores should not be used to rank the retrieval setups.

### Spend

| Step | Estimate | Actual |
| --- | --- | --- |
| Gate: 25 reviewed rows | $0.0080 | $0.0425 |
| Re-judge tuning run (24 of 32 replies cached from the gate) | $0.0101 | $0.0113 |
| Re-judge held-out hybrid_rerank | $0.0048 | $0.0234 |
| Re-judge held-out vector, attempt stopped by a network error | | $0.0015 |
| Re-judge held-out vector, retry | $0.0050 | $0.0235 |
| **Total** (cap $0.20) | $0.0279 | **$0.1022** |

The failed attempt's figure comes from the cached replies; a call cut off by the error, if billed, would not show.

## Code-screen fix for q36, and judge freeze (2026-12-07, no paid calls)

**Fix (code screen only).** `hedge_objection_stands` counted a remedy sentence as a statement about the hedged cause. A
sentence now counts only if it shares words with the hedged report sentence **and** either uses cause or hedge wording,
or matches that sentence at least as well as any unhedged one. The judge prompt, the policies and the other code checks
did not change. The test uses the unedited raw reply for held-out hybrid_rerank q36 and failed before the fix.

**Offline replay.** The cached raw replies were re-screened with model calls blocked: the three baselines, the 25 rows
in `data/REVIEW.md` and the 10 earlier human-reviewed rows. No reply was missing, and before the fix the replay
reproduced every saved verdict. After it, **one verdict changed**: q36 in held-out hybrid_rerank, unfaithful →
faithful (it is one of the 10 earlier rows).

| Set | before | after |
| --- | --- | --- |
| 25 rows in `data/REVIEW.md` (q16, q22, q58 human-reviewed; 22 second-model-checked) | 24 of 25 | **24 of 25** (miss: q22) |
| 10 earlier human-reviewed rows | 9 of 10 | **10 of 10** |

**q22 and q36 are now development rows**: the next policy comes from q22 and this fix from q36, so agreement on either
is not a test. The 10 of 10 is a result after fitting to its one miss.

Scores, all model-judged. The run files now record `single_pass_screenfix` and keep the three earlier sets.

| Run | single_pass_no_checks | single_pass_checked | single_pass_policies | **single_pass_screenfix** |
| --- | --- | --- | --- | --- |
| s2-final-tune40-hybrid-rerank | 0.625 (20/32) | 0.531 (17/32) | 0.531 (17/32) | **0.531** (17/32) |
| s2-final-heldout-hybrid-rerank | 0.533 (8/15) | 0.467 (7/15) | 0.400 (6/15) | **0.467** (7/15) |
| s2-final-heldout-vector | 0.5625 (9/16) | 0.4375 (7/16) | 0.4375 (7/16) | **0.4375** (7/16) |

The gate was run before this fix. Its 25 verdicts are unchanged by it, but the gate was not run again as a new test.

### The judge is frozen

**No further judge changes until the next human-labelled set has been used.** That covers the judge prompt and rubric,
the code checks and the objection screen. The printed-reports policy recorded above waits for that change. A fault found
in the meantime is logged, not fixed.

## Staged answer re-run and blind check (pre-registered 2026-12-08, before any paid call)

**Judge frozen.** `single_pass_screenfix` (the `single_pass_policies` prompt with the code-screen fix). No judge, policy
or screen change during this task.

**Re-run.** New answers with the current answer prompt and opening-line check, `hybrid_rerank`, saved under new names;
all earlier runs are kept. Tuning (40 questions) first, then stop and report; held-out (20) only after the user's OK.
Held-out vector is skipped. Caps: tuning $0.50 (answers and judge), held-out $0.30, total $0.80. No retry past a cap.
The answer cache was checked offline with model calls blocked: all 40 tuning and 20 held-out questions would call the
model, so no old answer can be reused.

**Blind check.** After both stages:
- **Draw.** 12 answers at random, seed 20261208, from all new answers that are not refusals, across tuning and held-out
  together, excluding the question ids the user has already labelled: q16, q22, q34, q36, q37, q38, q43, q44, q46, q48,
  q49, q50, q58. The draw is `python -m src.eval.blind_check draw`, sorted by id before sampling, made once.
- **Sheet.** Question, answer and cited reports only. No judge verdicts, claim flags or scores.
- **Labels first.** The user labels each row faithful or unfaithful. Judge verdicts for those 12 are shown only after
  the labels are recorded. Until then, judged run files are kept out of the repo (`storage/blind/`), and reports give
  totals only, with no per-question verdicts or flags for the new answers.
- **Pass rule.** At least 10 of 12 agree **and** at most 1 false pass (judge faithful, user unfaithful). Below that, the
  judge stays "model-judged, not validated" in all docs. The counts are reported either way.
- **Limits.** n=12 is small and it is one test set. The user labels by their own judgement; a disagreement that comes
  from a policy the frozen judge does not have (such as the printed-reports policy) still counts as a disagreement.

### Tuning stage, first attempt: wrong answer model, stopped before judging (2026-12-08)

The tuning answers were generated by **`anthropic/claude-haiku-5.5`**, not `anthropic/claude-sonnet-5.5`, which wrote
every saved answer run being compared against. The local `.env` sets `DRILLLENS_ANSWER_MODEL`; the code default is
Sonnet. This was not checked before the run. The cache check done beforehand could not catch it: it showed that no
answer would be reused, not which model would write it.

**The judge was not run**, and held-out was not started. A before/after comparison on these answers would mix a model
change with the prompt change, and the judge model is the same Haiku model. The run is kept as
[s3-tune40-hybrid-rerank-haiku-answers.json](src/eval/runs/s3-tune40-hybrid-rerank-haiku-answers.json) and is **not part
of the pre-registered re-run**; its answers do not enter the blind draw.

Code-measured only (no model judging), against the saved Sonnet run, so the model differs:

| Tuning, 40 questions | saved run (Sonnet) | this run (Haiku) |
| --- | --- | --- |
| recall@5 (retrieval, same in both) | 1.000 | 1.000 |
| refusal accuracy | 1.000 | 1.000 |
| first-attempt citation validity | 1.000 (check without the opening-line rules) | 0.900 (4 rejected, then passed on retry) |
| final openings flagged by the opening-line check | 3 of 32 | 0 of 32 |
| p50 latency | 8.95 s | 9.40 s |
| answer cost per query | $0.0087 | $0.0005 |
| answer spend | $0.3488 | $0.0216 (estimate was $0.35 to $0.38, made for Sonnet) |

The 0 flagged openings is by construction: an answer that fails the check is retried or refused.

### Answer output cap added mid-stage (2026-12-09, before the remaining paid calls)

The answer call sent no `max_tokens`, so OpenRouter reserved the model default (128,000 output tokens,
about $1.28 per Sonnet 5.5 request) against the key's in-flight budget. Two runs stopped with HTTP 402
(`in_flight_budget_exhausted`) after 14 and then 17 of 40 tuning answers, with balance available.

Setting recorded: the **answer call only** now sends `max_tokens=4096` (`ANSWER_MAX_TOKENS` in
`src/config.py`); the judge and the extractor send none, and the judge stays frozen. Every run file records
it as `config.answer_max_tokens`. The cap is not part of the cache key, so the 17 cached answers were reused,
not regenerated.

**Mixed settings in this run:** q01-q17 were generated without a cap (they came from the cache); q18-q40
were generated with the 4096 cap. If any answer reaches the cap (finish reason "length") the run stops and
reports it; it is not retried.

### Tuning stage result (2026-12-09), totals only, all model-judged

Sonnet 5.5 answers (`s3-tune40-hybrid-rerank`), frozen judge `single_pass_screenfix` (Haiku 5.5), judged on a copy
kept outside the repo. 32 answered questions scored, 8 refusals not scored.

| Tuning, 40 questions | saved Sonnet run | this run |
| --- | --- | --- |
| model-judged faithfulness | 0.531 (17/32) | 0.656 (21/32) |
| recall@5 | 1.000 | 1.000 |
| refusal accuracy | 1.000 | 1.000 |
| p50 latency | 8.95 s | 5.49 s (17 of 40 answers came from the cache) |
| answer cost per query | $0.0087 | $0.0049 mean, new answers only |
| first-attempt citation failures | | 1 (retried, passed) |
| "citation check failed" refusals | | 0 |
| judge opening-line citation objections | | 0 |

The two answer sets differ in more than the prompt (run-to-run variation, the cap on q18-q40), so the difference is not
a clean before/after of one change. Spend, tuning stage: $0.1142 + $0.0371 + $0.0256 + $0.1969 + $0.0463, about $0.420
of $0.50. The judge estimate was $0.0099 and cost $0.0463 (4.7x). No answer reached the 4096 cap.

### Protocol breach during the tuning check (recorded 2026-12-11, before any held-out call)

Per-row judge verdicts for q01-q20 and q59-q60, and a list of the unfaithful ids, were printed in session output while
checking the judge log for the tuning run. Those tuning rows are therefore **excluded from the blind draw**.

### Deviation from the registered blind draw (decided 2026-12-11, before any held-out verdict exists)

The registered draw was 12 rows from the new tuning and held-out answers together, minus the ids the user had already
labelled. Because of the breach above, the draw is now:
- **Pool:** the new **held-out** answers (hybrid_rerank, Sonnet 5.5, `max_tokens` 4096) that were answered, not refused.
  Tuning rows are not in the pool.
- **Exclusions:** none by question id. "Already labelled" means answer rows; a new answer to a question the user labelled
  before is a new row.
- **Unchanged:** seed 20261208, 12 rows, sorted by id before sampling, drawn once; the sheet has question, answer and
  cited reports only; the user labels before any judge verdict for those 12 is shown; pass rule at least 10 of 12 agree
  and at most 1 false pass, below which the judge stays "model-judged, not validated" in all docs. n=12 is small and it
  is one test set.
- **Reporting rule from now on:** totals and counts only, for any run; per-row verdicts, unfaithful ids and claim flags go
  only to files outside the repo.

### Held-out result, hybrid_rerank, Sonnet 5.5 answers (2026-12-11), totals only, all model-judged

`s3-heldout20-hybrid-rerank` (20 questions, `max_tokens` 4096 on every answer, none cached), frozen judge
`single_pass_screenfix` (Haiku 5.5), judged on a copy outside the repo. 15 answered questions scored, 5 refusals not scored.

| Held-out, 20 questions | value |
| --- | --- |
| model-judged faithfulness | 0.467 (7/15) |
| recall@5 | 0.938 |
| refusal accuracy | 0.950 |
| p50 latency | 9.70 s |
| answer cost per query | $0.0096 mean |
| first-attempt citation failures | 2 (retried; 0 "citation check failed" refusals) |
| judge opening-line citation objections | 0 |
| answered (non-refused) rows in the blind pool | 15 |

Spend, held-out stage: answers $0.1911, judge $0.0242, total $0.2153 of the $0.30 cap. Judge estimate $0.0046; x5 gave
$0.023, actual $0.0242. No answer reached the 4096 cap, and there was no 402. Whole task: tuning about $0.420 plus held-out
$0.215, about $0.635 of $0.80.

The blind draw was made once, on the held-out run only (see the deviation above): `data/blind_sheet.md` and
`data/blind_labels.csv` (labels blank). The sheet carries no judge output. No verdict for those rows has been shown.

### How the 12 blind labels were made (recorded 2026-12-11, before scoring)

**Deviation from the pre-registered "user labels first, then verdicts" step:** the reference labels are adjudicated after a
second-model check. The judge's verdicts were hidden throughout.
1. The user labelled all 12 rows first-pass (`data/blind_labels_firstpass.csv`): all 12 faithful.
2. A second-model reader (Claude, in chat, without any judge verdicts) flagged q31 and q34 as clear and q35, q44 and q45
   as borderline, each with verbatim quotes.
3. The user re-read those five rows and changed q31, q34, q35 and q45 to unfaithful, and kept q44 faithful. The result is
   the final labels (`data/blind_labels.csv`).

Wording: "human-reviewed" applies to the user's labels on these 12 rows only; the flags in step 2 are
"second-model-checked"; every pipeline score is "model-judged". Neither label file is edited. The score is taken against
both the final labels (the reference) and the first-pass labels (for the record).

### Blind check result (2026-12-11): below the pre-registered pass rule

Scored once, against the judged held-out copy (`storage/blind/s3-heldout-judged.json`, frozen `single_pass_screenfix`
judge, model-judged), on the 12 rows drawn with seed 20261208 from the 15 answered held-out rows. No label was changed
after scoring.

| Reference labels | agree (rule: at least 10) | false passes (rule: at most 1) | false fails | rule |
| --- | --- | --- | --- | --- |
| **Final** (human-reviewed, after the second-model check) | **9 of 12** | **0** | **3** | **below the rule** |
| First pass (all 12 faithful, human-reviewed) | 5 of 12 | 0 | 7 | below the rule |

Final labels: 8 faithful, 4 unfaithful. The judge called 5 of the 12 faithful and 7 unfaithful. Under the pre-registered
rule the judge therefore stays **"model-judged, not validated"** in all docs. Both reference sets have the same error
direction: the judge passed nothing the user marked unfaithful, and failed answers the user marked faithful. The final
set differs from the first pass only because of the adjudication after the second-model check; the first-pass line is
kept for the record, not as the reference.

The three rows where the judge and the final label disagree (all false fails; shown only after both tables were printed):

| Row | Judge | Final label | Deciding claim |
| --- | --- | --- | --- |
| q36 | unfaithful | faithful | Code check overturned a faithful verdict: "The cause was investigated as severe PDC bit wear from chert nodules in the Hesk Limestone" [line 0 states a hedged cause as confirmed]; second flag on line 1: "The investigation attributed the drop to severe PDC bit wear caused by chert nodules" |
| q43 | unfaithful | faithful | Code check overturned a faithful verdict: "Stuck at 2246 m while reaming in a high dogleg section, attributed to key seating." [line 4 states a hedged cause as confirmed] |
| q44 | unfaithful | faithful | Model objection, reason type `coverage_claim`: "The reports show one lost circulation event in the Torvik Sandstone" (the count is not stated in the cited report) |

Observations (not changes): two of the three misses come from the code hedge screen (`flat_hedged_cause`), on lines that
already carry hedging words in the answer ("investigated as", "attributed to"); q36 is the row that screen was fitted to,
and q43 is the row behind the earlier code-check change. q44 is the row the user kept faithful after the second reader
called it borderline. n=12 is small and this is one test set. The judge is not changed here; it stays frozen, and any
change needs a new human-labelled set. The first-pass labels (all 12 faithful) and the adjudication show how much the
reference depends on the labelling process: 4 of the 12 labels changed (q31, q34, q35, q45), which moved agreement from 5 to 9.
