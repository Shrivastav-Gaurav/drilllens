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
| LLMs | OpenRouter. Small model `anthropic/claude-haiku-5.5` for extraction, answer model `anthropic/claude-sonnet-5.5`. Override with `DRILLLENS_SMALL_MODEL` / `DRILLLENS_ANSWER_MODEL` |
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
