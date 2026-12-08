# Main Pipeline

```mermaid
flowchart TD
    Q[Question and optional card selection] --> I[Document identification: CAS, ICSC, name]
    I -->|Ambiguity| C[Request clarification and candidates]
    I --> S[search_sds: BM25 over selected ICSC fields]
    S --> T{Question type}
    T -->|Compatibility| R[check_compatibility: code only]
    T -->|Classification| G[get_ghs: literal text and H-codes]
    T -->|Other question| L[LLM or raw excerpts without LLM]
    L --> V[JSON and V2 evidence verification]
    R --> A[Answer JSON]
    G --> A
    V --> A
    A --> UI[CLI / Streamlit / evaluation]
```

## Corpus and search

Input — current `data/processed/substances.csv` and sources `data/raw/sds/ILO/`.
A chunk belongs to one field of one card, max 1500 characters. Exact substrings, units,
and measurement conditions are preserved. Every non-empty text is verified for presence
in the source HTML with whitespace normalization; a field is not replaced by a similar
field from another document. `source_sha256` pins source bytes; the manifest captures
CSV and all sources.

BM25 is implemented locally with Russian/English Snowball stemming. Substance metadata
and Russian field names participate in search but do not become fabricated evidence text.
Document and field filters are applied before output. Search runs separately for each selected
document and returns up to `top_k` chunks per document.

Identity resolution — by explicitly selected doc_id, CAS, ICSC, or name from source.
A shared CAS across multiple cards and identical names of different forms require selection.
An unknown second CAS is not ignored. Synonyms and trade names from LLM memory are not added.

## Tool contracts

| Tool | Input | Output | Limits |
|---|---|---|---|
| `search_sds` | query, doc_ids?, fields?, cas?, section?, top_k | ranked `ScoredChunk` | reads local index; name kept for compatibility |
| `get_ghs` | doc_id or cas | source classification, explicit H-codes, citations, complete_ghs=false | no text-to-code inference, no completeness promise |
| `check_compatibility` | classes and sources, storage mode/quantity, confirmed scope, risk assessment for doc_id pair | verdict, version, sources, missing inputs | unconfirmed conditions return insufficient_data |

Errors: `ToolError` with `not_found`, `ambiguous`, `invalid_input`, or `unavailable`.
All tools have no external side effects; tool selection is performed by code.
Supplier and concentration are not inferred from CAS. A user-supplied class source
does not imply automatic SDS authenticity verification or classification correctness.

## TRGS 510 status

`data/raw/trgs_510.pdf` — a brief reference, not the full regulatory text.
`data/raw/TRGS-510_EN_2014-11.pdf` — a pinned historical edition, January 2013,
amended 19 November 2014. SHA-256:
`fb579a16f19c46a68d5549723e22e30ef514c38496e2dee73ede9ce0e4ff0bb4`.

This edition is not the latest for practical use. Official publications:
[BAuA — TRGS 510](https://www.baua.de/DE/Angebote/Regelwerk/TRGS/TRGS-510).

The checker first looks for an explicit ICSC separation instruction and a matching hazard
label in the other card. A documented separation is shown without asking for quantity.
Otherwise the checker evaluates the reviewed TRGS cases below. The compatibility table
`data/reference/trgs510_compatibility.csv` remains reference data. A storage decision requires
the conditions and source evidence for the applicable rule. The storage class resolver follows
the order of the supported branches in Appendix 4 of the pinned TRGS PDF. It considers both
the primary and subsidiary transport hazards and checks the ICSC labelling or physical state
for branches that require corroboration. Ambiguous forms, conflicts, and classifications
that depend on unverified product combustibility are referred for manual review.
The caller provides storage mode, quantity and warehouse scope, plus classes and sources
for products without a reviewed assignment or with a product-specific classification.

A narrow scope rule is verified: §1(4), item 3, PDF page 5, excludes
`bulk materials stored in bulk`. Input `loose_bulk` means bulk storage without packaging,
not sacks/Big Bag/IBC. Output — insufficient_data with source; not permission nor prohibition.
The PDF hash is verified before use. If the file changes or is missing — unavailable.

A second rule — §7.1(8), PDF page 23: joint storage is prohibited if it causes
a substantial risk increase. Only a narrow variant is supported:
both classes belong to {3, 5.1B}; quantity >200 kg (Table 1, page 3);
ordinary warehouse storage in portable containers; the user confirmed no exclusions
under §1(4), §7.1(10–11); sources for both classes exist and a separate risk assessment
for the specific doc_id pair confirms substantial risk increase. When all conditions are met —
`separate` with citations from pages 3 and 23. The 200 kg threshold inclusive is not covered.
Reducing quantity or lacking confirmation is not interpreted as permission.
The model does not compute chemical reactions or confirm user risk assessments.

## Generation, variants, evidence

`Agent` — a fixed workflow; at most one model call. Native function calling
is not needed: search results and permitted tool calls are controlled by code.
V1/V2 share the same corpus, BM25, routing, and rules. The V2 difference is the input
filter, exclusion of chunks with explicit model instructions, and citation/field validation.

The LLM receives the question and JSON evidence. The top-level instruction declares evidence as data.
For HTML, `Citation` requires doc_id, field, source, and quote; SDS section/page are not assigned.
V2 verifies source ownership in the output, exact quote presence, and literal origin of
structured fields/H-codes. The model's general answer remains a paraphrase: these checks
do not prove logical entailment of every sentence from the source.

The schema accepts legacy SDS links alongside the ICSC field citations used in the current golden set.

## Launch and reproducibility

CLI: `python -m chemsafety.cli`, UI: `streamlit run src/chemsafety/app.py`.
They use the same `Agent`, `Corpus`, `BM25Index`, and settings as `eval.run`.
Without LLM, the UI explicitly shows the raw excerpts mode; V1/V2 are not presented
as verified generation. The CLI allows passing `--doc-id` and JSON compatibility context;
the UI — selecting documents and setting context via form. Disambiguation is done
by resubmitting with card selection.

`scripts/build_index.py` exports verifiable chunks/manifest; runtime rebuilds
BM25 from the current CSV, not trusting a stale index. The UI caches only shared data and index;
answer state and traces are isolated per session. The cache updates on CSV/HTML changes.
API keys are not included in tool parameters or results. Traces may contain questions
and document text: these are session working data, not public telemetry.
