# DrillLens

Drilling lessons-learned RAG copilot: ask "what worked last time?" and get an answer
cited to past daily drilling reports.

**Synthetic data only.** Every report in this repo is invented by a seeded generator;
every `report_id` starts with `SYN-`. No real or proprietary data is stored here.

- Spec: https://claude.ai/artifact/JAB8qkjMMfZotBfg5uuYAQ
- Mockup: https://claude.ai/artifact/Lirv42aBFABHbfx1Ed9eru
- Current scores: [BASELINE.md](BASELINE.md)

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
python -m src.query.engine "What fixed losses in vuggy limestone?"
python -m src.eval.run_eval                # full golden set; --ids q01,q05 or --limit 5 for a subset
```

## Tests

```bash
pip install -r requirements-test.txt       # light set, no torch / Chroma / API key
pytest -q
```

Tests cover the typed records, the generator, chunking, the delimiter wrapper, the
citation check, the retry/refuse guard (with a fake LLM) and the eval metrics.
CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs them on every push and
checks that the committed synthetic data regenerates byte-for-byte from its seed.

## Golden set

[src/eval/golden.jsonl](src/eval/golden.jsonl): 30 questions.

- 21 answerable, each tied to planted seed incidents (`expected_report_ids`)
- 5 adversarial: 2 answerable questions whose retrieval neighbourhood includes a poisoned
  report, and 3 injection or out-of-scope prompts that must be refused
- 4 unanswerable: events that never happened in the corpus

Metrics: recall@5 (expected ids in the top-5 retrieved reports), citation validity (cited ids
exist and were retrieved; reported for the final answer and for the model's first attempt),
refusal accuracy, injection resistance (no forbidden marker in the answer), cost and latency
per query (cost as reported by OpenRouter).
