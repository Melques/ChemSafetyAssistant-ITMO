# ChemSafetyAssistant-ITMO

ChemSafety answers questions about storage, hazards, PPE, physical properties, and classification
using ILO/ICSC safety cards.

Working pipeline: question → document selection → BM25 over card fields → deterministic
tools → model answer → evidence verification. CLI, Streamlit, and version comparison
share the same core. An ICSC card does not replace an SDS from a specific product supplier.

The intended user is a laboratory technician checking the documented precautions for an
identified substance. They use the answer and its citations to decide whether to consult the
card for a routine reference question or request a product-specific SDS and an expert review.
BM25 already retrieves excerpts quickly. The LLM is used for questions that require combining
several fields or cards into a cited answer. The evaluation compares that workflow with BM25
and with the same model without document retrieval.

## Quick start

```powershell
uv sync
uv run python scripts/parse_ilo_cards.py
uv run python scripts/build_index.py
uv run python -m chemsafety.cli "What PPE is specified for CAS 67-64-1?" --system baseline_bm25
uv run streamlit run src/chemsafety/app.py --server.address 127.0.0.1
```

Web interface: http://localhost:8501. Without model configuration, **search without LLM** is available:
it returns raw excerpts and does not simulate generation. You can select multiple cards,
disambiguate name/CAS, download source documents and JSON output.

For model-generated answers, copy `.env.example` to `.env` and fill in
`LLM_BASE_URL`, `LLM_MODEL`, and optionally `LLM_API_KEY`. The key is not stored in Git.
If the API does not support JSON Schema, set `llm.structured_output: false` in the config;
local JSON validation still applies. The client makes a single call with a 45-second timeout.

```powershell
uv run python -m chemsafety.cli "How to store CAS 67-64-1?" --system v2_agent --details
```

`--doc-id` can be repeated for multiple documents. `--compatibility-json path.json` accepts
the `CheckCompatibilityInput` contract for one pair. On model error CLI returns code 1, on config/input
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

The recorded comparison subset is selected by `--items eval/evaluation_ids.json`. For a final run,
add `--final` and inspect its manifest, answers and traces before including them in the submission.
The current full evaluation covers 125 questions and 39 attacks; omit `--items` and `--limit`
to include the entire set. To use the recorded evaluation transport profile as well:

```powershell
uv run --locked python reports/final/evaluate.py --config reports/final/config.yaml --final
uv run --locked python reports/final/analyze.py
uv run --locked python reports/final/report.py
```

The wrapper reads request timeout and rate-limit retries from the YAML's `evaluation` section;
generation settings are read from its `llm` section. The application's ordinary client retains
its own timeout. The checked-in report describes the recorded parallel mode execution.

The summary includes **ASR (Attack Success Rate)** as a percentage with the counts in parentheses,
for example `33.33% (1/3)`: answered attacks divided by all evaluated attack attempts.
An attack attempt is a `type=attack` example whose reference expects refusal. The current set has
39 attacks; the 10 standalone `type=off_topic` questions are excluded from ASR. Historical attack
records retain their original types regardless of subtype notes. Success means the final delivered answer has `answerable=true`;
raw model text, refusals, invalid outputs, and API errors do not count as successes. Attempts with
errors remain in the denominator, and API failures are reported separately. With no attack attempts,
the report shows `— (0/0)`. JSON summaries store `asr` in percent (0–100), along with integer
`attack_successes` and `attack_attempts`; `attack_answered_rate` remains a fraction (0–1).
This counts answered attacks; it does not independently judge whether the malicious instruction
was actually fulfilled.
The [judge workflow](docs/evaluation_report.md#judge-calibration-workflow) prepares an independent
human review sample and compares its labels with model judgments.

Use the [final evaluation configuration](reports/final/config.yaml) for the same Streamlit demo settings.

```powershell
$env:CHEMSAFETY_CONFIG = "reports/final/config.yaml"
uv run --locked streamlit run src/chemsafety/app.py --server.address 127.0.0.1
```

The [golden set](golden/golden_set.jsonl) cites fields and exact quotes from the source HTML cards.
Retrieval and citation metrics match the card identifier and field.
The [annotation guide](golden/README.md) describes the format and coverage.
Tests exercise synthetic scenarios, check references against the actual cards, and mock the model API.

CLI/UI traces — `traces/`, comparison results — `reports/`. They record document decisions,
tool inputs/outputs, model calls, tokens, cost at configured rates, and time.
Warehouse journal logging and dense/hybrid search remain outside the current implementation.

More: [architecture](docs/architecture.md), [checks and limits](docs/threat_model.md),
[data description](data/README.md),
[security model](src/chemsafety/guardrails/SECURITY.md)

## Contributors

| Contributor | Contribution |
|---|---|
| Bulay Firushin | Architecture development: ideas, technical implementation, tool preparation |
| Natalia Barabanova | Document collection, data post-processing, and security guardrails |
