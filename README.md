# ChemSafetyAssistant-ITMO

Chemical safety assistant based on ILO/ICSC safety cards: storage, hazards, PPE,
physical properties, and classification. Course project "ML in Industry 2026", ITMO University.

Working pipeline: question → document selection → BM25 over card fields → deterministic
tools → model answer → evidence verification. CLI, Streamlit, and version comparison
share the same core. An ICSC card does not replace an SDS from a specific product supplier.

## Quick start

```powershell
uv sync
uv run python scripts/parse_ilo_cards.py
uv run python scripts/build_index.py
uv run python -m chemsafety.cli "What PPE is specified for CAS 67-64-1?" --system baseline_bm25
uv run streamlit run src/chemsafety/app.py --server.address 127.0.0.1
```

Web interface: http://localhost:8501. Without model configuration, **search without LLM** is available:
it returns raw excerpts and does not simulate generation. You can select up to two cards,
disambiguate name/CAS, download source documents and JSON output.

For model-generated answers, copy `.env.example` to `.env` and fill in
`LLM_BASE_URL`, `LLM_MODEL`, and optionally `LLM_API_KEY`. The key is not stored in Git.
If the API does not support JSON Schema, set `llm.structured_output: false` in the config;
local JSON validation still applies. The client makes a single call with a 45-second timeout.

```powershell
uv run python -m chemsafety.cli "How to store CAS 67-64-1?" --system v2_agent --details
```

`--doc-id` can be repeated for two documents. `--compatibility-json path.json` accepts
the `CheckCompatibilityInput` contract. On model error CLI returns code 1, on config/input
file error — 2; a factual `insufficient_data` is not a program crash.

## Sources and current version limits

- `data/processed/substances.csv`: 1691 cards, 50 original fields. Text is primarily Russian.
- `data/raw/sds/ILO/`: source HTML. The `source` field must point to an existing file;
  after renames, rebuild the CSV. Values are verified against the source HTML.
- `data/processed/chunks.jsonl`: chunk export; the adjacent manifest contains SHA-256 of
  CSV and sources. BM25 is built in-memory from the current CSV and does not use stale exports.
- Meganorm/Gostassistant are not included in this pipeline.
- The GHS tool returns literal classification text and only explicitly recorded H-codes.
  An empty code list does not mean absence of hazards; GHS completeness is not claimed.
- **The full TRGS class pair table is not yet used for decisions.**
  The source CSV lacks disclosed conditions and sufficient binding to a document edition.
  An `allowed` row in the source CSV does not grant permission. Implemented: input validation,
  scope exclusion for bulk storage, and a narrow prohibition under §7.1(8) for already
  risk-assessed substantial risk increase (classes 3/5.1B, over 200 kg,
  confirmed scope and input sources). Everything else — `insufficient_data`.
  This is a pinned historical 2013/2014 edition, not a full current regulatory check.

## Answers and sources

`Answer` contains `answerable`, `verdict`, `answer`, structured fields, and `citations`.
On ambiguity, `clarification_required` and candidates for selection are added.
For HTML, a link looks like `{doc_id, field, source, quote}`; `section` and `page` are null.
The quote is an exact substring of the found chunk. SDS page and section numbers are not fabricated.
The legacy format `{doc_id, section, page}` is supported for backward compatibility.

## Variants and verification

| System | Behavior |
|---|---|
| `baseline_closed_book` | Existing generation without retrieval, requires a model |
| `baseline_bm25` | Search and raw excerpts without LLM |
| `v1_rag` | Document selection, BM25, tools, and generation |
| `v2_agent` | Same fixed pipeline + instruction filters and exact-citation verification |

```powershell
uv run pytest -q
uv run python -m eval.run --systems baseline_closed_book,v1_rag,v2_agent
```

The golden set was **not modified** during pipeline implementation. Existing SDS locators in it
are not equated to new HTML fields; citation metrics require accounting for this incompatibility.
New tests use separate synthetic fixtures, real cards, and API transport mocking.
These tests are not an evaluation of a real model's quality or a chemical expert review.

CLI/UI traces — `traces/`, comparison results — `reports/`. They record document decisions,
tool inputs/outputs, model calls, tokens, cost at configured rates, and time.
Warehouse journal logging, dense/hybrid search, and LLM-judge remain outside the current implementation.

More: [architecture](docs/architecture.md), [checks and limits](docs/threat_model.md),
[data description](data/README.md),
[security model](src/chemsafety/guardrails/SECURITY.md)

## Contributors

| Contributor | Contribution |
|---|---|
| Bulay Firushin | Architecture development: ideas, technical implementation, tool preparation |
| Natalia Barabanova | Document collection; Data post-processing; Security, guardrails; Presentation preparation |
