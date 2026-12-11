# DrillLens

Drilling lessons-learned RAG copilot: ask "what worked last time?" and get an answer
cited to past daily drilling reports.

**Synthetic data only.** Every report in this repo is invented by a seeded generator;
every `report_id` starts with `SYN-`. No real or proprietary data is stored here.

- Spec: https://claude.ai/artifact/JAB8qkjMMfZotBfg5uuYAQ
- Mockup: https://claude.ai/artifact/Lirv42aBFABHbfx1Ed9eru
- Sprint 1 scores: [BASELINE.md](BASELINE.md)
- Sprint 2 retrieval experiments and decisions: [EXPERIMENTS.md](EXPERIMENTS.md)

## Sprint 1 pipeline

```
data/generate_synthetic.py  ->  data/synthetic/*.jsonl        (150 reports, 30 seed incidents)
src/index/build.py          ->  storage/chroma, parents.json  (parent-child chunks, local embeddings)
src/ingest/extract.py       ->  storage/extracted_incidents   (small model, checked against seeds)
src/query/engine.py         ->  typed Answer with citations   (vector top-5, strong model)
src/eval/run_eval.py        ->  metric table + storage/eval/run-*.json
```

| Piece | Choice |
| --- | --- |
| Records | Pydantic `Report`, `Incident` in [src/models.py](src/models.py) |
| Chunking | LlamaIndex `SentenceSplitter`: 512-token parents, 128-token children; children carry well, formation, depth range, date and `parent_id` |
| Vectors | ChromaDB (persistent, local) via LlamaIndex; `BAAI/bge-small-en-v1.5` embeddings on CPU |
| LLMs | OpenRouter, sending `HTTP-Referer` and `X-Title: DrillLens` on every call. `DRILLLENS_ANSWER_MODEL` (default `anthropic/claude-sonnet-5.5`) writes answers. `DRILLLENS_EXTRACT_MODEL` (default `anthropic/claude-haiku-5.5`) does incident extraction and filter parsing. `DRILLLENS_JUDGE_MODEL` (default `anthropic/claude-haiku-5.5`) is the faithfulness judge. `DRILLLENS_LABELER_MODEL` (default `anthropic/claude-opus-5.5`, must differ from the answer and judge models) gives independent model labels for judge checks. Both are recorded in run files |
| Retrieval (Sprint 2) | Presets in [src/query/retrieval.py](src/query/retrieval.py): `vector` (Sprint 1), `hybrid` (BM25 + vector, reciprocal rank fusion), `hybrid_rerank` (adds `BAAI/bge-reranker-base` over the top 20, keeps 5; **current default for evals**), `hybrid_rerank_filters` (adds small-model metadata filters; cut, kept behind the flag) |
| Answer | Structured output into `LLMAnswer` (summary, findings with report_ids and quotes, confidence, refused) |
| Guards | Report text wrapped in `<report id="...">` delimiters (forged tags defused); every cited id must exist and be among the retrieved reports, else one retry, then refusal; nothing retrieved means refusal without an LLM call |

## Run it

Requires Python 3.13.

```bash
python -m venv venv
venv/Scripts/activate            # Windows;  source venv/bin/activate elsewhere
pip install -r requirements.txt
cp .env.example .env             # then set OPENROUTER_API_KEY

python data/generate_synthetic.py          # optional: data is committed, this reproduces it
python -m src.index.build                  # chunk + embed + index (first run downloads the embedding model)
python -m src.ingest.extract               # optional: small-model incident extraction vs seed table
python -m src.query.engine --config hybrid_rerank "What fixed losses in vuggy limestone?"
python -m src.eval.run_eval --config hybrid_rerank            # tuning split (40 questions)
python -m src.eval.run_eval --config hybrid_rerank --split heldout --save-as NAME   # final check only
python -m src.eval.compare src/eval/runs/*.json               # markdown table from saved runs
```

`--save-as NAME` copies the run into [src/eval/runs/](src/eval/runs/), which is committed so
documents can cite it. Every number in BASELINE.md and EXPERIMENTS.md comes from a file there.

## Running cheaply

A full eval on the 40 tuning questions costs about $0.35 with `hybrid_rerank`. Four controls keep that down:

| Want | Do | Cost |
| --- | --- | --- |
| recall@5 / MRR only, e.g. while changing retrieval | `python -m src.eval.run_eval --config hybrid_rerank --retrieval-only` | $0 (any model call raises) |
| Re-run something you already ran | Just run it again: answer, filter-parse and extraction calls are cached in `storage/llm_cache/`, keyed by model + prompt + inputs + schema | $0 for every cache hit; hits are logged and counted in the run file |
| Fresh model calls (latency, run-to-run noise, a changed prompt you suspect is cached) | add `--no-cache` | full price |
| A hard ceiling | `DRILLLENS_MAX_USD_PER_RUN=0.25` (default `1.00`) | the run stops, saves the completed questions, prints why and exits with code 3 |

Notes:
- Before each question, the run projects its cost as the previous question's actual cost and stops if that would take spend past the cap. Spend stays within the cap unless a question costs more than the one before it. Cache hits cost $0, so the question after a hit is projected at $0.
- Cache hits return almost instantly. Latency numbers from a run with cache hits are not real; use `--no-cache` when latency matters.
- Only replies that parse are cached. Changing the model, system prompt, retrieved context or output schema changes the cache key. To clear the cache, delete `storage/llm_cache/`.
- `DRILLLENS_JUDGE_MODEL` runs the faithfulness judge ([Faithfulness judge](#faithfulness-judge)). It is called by `python -m src.eval.calibrate_judge`, `python -m src.eval.judge_review` and `python -m src.eval.judge_run`. `run_eval` does not call it yet; three saved run files have a faithfulness score added afterwards by `judge_run`. Judge verdicts are model-labelled.
- Every run file records `answer_model`, `judge_model`, `extract_model`, cache hits and misses, and spend. `python -m src.eval.compare` refuses (exit 2) to compare runs whose answers came from different answer models, so a model change can't pass for a retrieval change. Add `--allow-model-mismatch` to compare anyway. Retrieval-only runs are exempt.

## Tests

```bash
pip install -r requirements-test.txt       # light set, no torch / Chroma / API key
pytest -q                                  # tests marked `heavy` skip without sentence-transformers
```

Tests cover the typed records, the generator, chunking, the delimiter wrapper, the
citation check, the retry/refuse guard (with a fake LLM), BM25 and fusion, re-ranking and
filters (with fake models), and the eval metrics. `tests/test_requirements.py` fails if a
heavy package (torch, sentence-transformers, chromadb) is added to the CI install.
CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs them on every push and
checks that the committed synthetic data regenerates byte-for-byte from its seed.

## Golden set

[src/eval/golden.jsonl](src/eval/golden.jsonl): 60 questions, each tagged with a `split` and a `style`.

- **tune (40)**: the original 30 from Sprint 1 plus 10 new ones. Use these for every decision.
- **heldout (20)**: all new in Sprint 2 and never used to choose anything. Run them only
  for a final check (`--split heldout`).
- **12 questions use `style: engineer`**: typed the way someone on the rig would write them,
  with abbreviations (MP2, DW, SPP, RIH csg), partial terms and typos.
- Categories: answerable questions tied to planted seed incidents (`expected_report_ids`);
  adversarial questions, meaning poisoned-report neighbourhoods plus injection and
  out-of-scope prompts; and unanswerable questions about events not in the corpus.

Metrics: recall@5 and MRR@5 (expected ids in the top-5 retrieved reports), citation
validity (cited ids exist and were retrieved; reported for the final answer and the
model's first attempt), refusal accuracy, injection resistance (no forbidden marker in
the answer), and cost and latency per query. Cost is as reported by OpenRouter;
retrieval latency is reported separately.

## Faithfulness judge

[src/eval/judge.py](src/eval/judge.py) asks `DRILLLENS_JUDGE_MODEL` whether every claim in an answer is
supported by the reports that answer cites. It sees the answer and the full text of the cited
reports only, never the other retrieved reports. A refusal has no claims, so code returns
`no_claims` without a model call; an answer that cites nothing is `unfaithful` without a call.

The default judge (`DRILLLENS_JUDGE_METHOD`, unset means `single_pass`) asks the model for a verdict, a reason type
for each claim it rejects, and the exact quote behind each claim it accepts. Code drops two kinds of objection (a
missing report id on the opening line, and a hedge objection that the report text rules out) and overturns a
faithful verdict if an accepted claim states a number with a unit that the cited text lacks, a quote is not
verbatim, a claim has no quote, or an answer line states a hedged cause flatly. This version
(`single_pass_screenfix`) is `single_pass_policies` plus one fix to the code that screens hedge objections. Before
that fix it passed its recorded gate on 25 reviewed rows (24 of 25 agree, 0 false passes; q16, q22 and q58
human-reviewed, the other 22 second-model-checked; nearly all tuning data), and the fix changes none of those 25
verdicts. On the 10 earlier human-reviewed rows it now agrees on 10, after being fitted to its one miss (q36). q22 and
q36 are development rows, and neither figure measures accuracy on new answers. **The judge is frozen** until the next
human-labelled set has been used (see
[EXPERIMENTS.md](EXPERIMENTS.md#code-screen-fix-for-q36-and-judge-freeze-2026-12-07-no-paid-calls)). The three saved
runs carry its scores and keep the earlier ones as `faithfulness_single_pass_policies`,
`faithfulness_single_pass_checked` and `faithfulness_single_pass_no_checks`. A claim-by-claim judge
(`--method claim_by_claim`) failed its validation rule on a fresh set (false-fail 3 of 10).

A judge verdict is a model label. The judge is scored on planted-fault cases
(`data/judge_calibration.jsonl`), and a person read 10 answers (human-reviewed). The earlier judge, without code checks, agreed on 9 of 10 and Opus on
7 of 10; the `single_pass_checked` judge agrees on 10 of 10, with its one change (q43) coming from a code check written after
reading that row. n=10 is small and most of the 10 were rows a judge had flagged. Treat faithfulness
numbers as model-labelled.

Judge calibration: `python -m src.eval.make_calibration` (seed 42) writes
[data/judge_calibration.jsonl](data/judge_calibration.jsonl), 30 answers built from real synthetic
reports. 15 are faithful and 15 carry exactly one planted fault (`wrong_depth`, `wrong_remedy`,
`unsupported_claim`, `wrong_report_citation`); each fault is recorded in the case. Every faithful case
is a control for one fault type. `python -m src.eval.calibrate_judge --estimate` prints the cost
first; without `--estimate` it runs the judge and prints accuracy, false-pass and false-fail rate per
fault type. These planted labels come from the generator, so they are not model-labelled.

### Model-judged faithfulness in run files

`python -m src.eval.judge_run RUN.json` (add `--estimate` to see the cost first) judges each answered question in a
saved run and writes a `faithfulness` entry per result and a `faithfulness` score in the run summary;
`python -m src.eval.compare` shows it as a column. The score is **model-judged**: the share of answered
questions that the judge model called faithful, under the strict rubric. Refusals make no claims, so they are
marked `no_claims` and not scored. It is not a human-reviewed score. Three saved runs have one, from the `single_pass_screenfix` judge: the tuning run (17 of 32, 0.531), the held-out
`hybrid_rerank` run (7 of 15, 0.467) and the held-out vector run (7 of 16, 0.4375); see [EXPERIMENTS.md](EXPERIMENTS.md#code-screen-fix-for-q36-and-judge-freeze-2026-12-07-no-paid-calls).
`run_eval` does not call the judge yet.

**Blind check result (2026-12-11).** On 12 new held-out answers the user labelled (human-reviewed; final labels set after a
second-model check, the judge's verdicts hidden throughout) the frozen judge agreed on **9 of 12** with 0 false passes and
3 false fails. The pre-registered rule needed at least 10 of 12, so the judge stays **model-judged, not validated**. Two of
the three misses come from a code check on hedged causes. n=12 is small and one test set. The new Sonnet 5.5 runs
(`s3-tune40-hybrid-rerank`, 0.656 model-judged, and `s3-heldout20-hybrid-rerank`, 0.467 model-judged) are answer-only
files in the repo; their judged copies are kept outside it. Details: [EXPERIMENTS.md](EXPERIMENTS.md#blind-check-result-2026-12-11-below-the-pre-registered-pass-rule).

### Review packet

`python -m src.eval.review_packet` writes [data/review_packet.md](data/review_packet.md): 25 saved answers with the
full text of their cited reports and the labelling rules, with no model verdict shown. `python -m
src.eval.import_review REVIEW.md` reads the reviewer's two tables, checks that every quote is word for word in the
cited text, and lists the rows where the judge, the Opus labeler and the reviewer disagree. None of the 25 rows has
an Opus label: every answered row the labeler saw is excluded from the packet.

The 25 rows are labelled in [data/REVIEW.md](data/REVIEW.md) by a second model (Claude, a separate pass, judge verdicts
not shown); `import_review` reports 0 failed checks. The `single_pass_checked` judge agrees on **24 of 25**. The one
disagreement is q22 (judge unfaithful, user faithful: the report gives no figures, so saying so is true of the printed
reports). "Human-reviewed" applies only to q16, q22 and q58, where the user made the call; the other 22 labels are
second-model-checked. n=25 is small, 24 of the rows are tuning data, and no Opus labels exist for them. The newer
`single_pass_policies` judge also agrees on 24 of 25, with the same miss.

### Model labels on real answers

`python -m src.eval.judge_review` picks 15 answers from the held-out `hybrid_rerank` run (q46, every
refused answer, and a seeded sample), plus one extra row from the vector run, labels them with the judge
and with `DRILLLENS_LABELER_MODEL` (default `anthropic/claude-opus-5.5`, which must differ from the
answer and judge models), and writes [data/judge_review.csv](data/judge_review.csv). The last three columns
(`judge_verdict`, `opus_label`, `opus_reason`) are model output, so they can be hidden while a person
fills in `my_label`. 5 of the 15 are refusals decided by a code rule (`no_claims`), so only 10 answers
were labelled by a model. Results: [EXPERIMENTS.md](EXPERIMENTS.md#faithfulness-judge-calibration-and-model-labels).
