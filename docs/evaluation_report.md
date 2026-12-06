# Evaluation Report

## Conditions

- Golden set: N questions (by type — table from golden/README.md), commit:
- Model, generation parameters, run date:
- Command: `uv run python -m eval.run --final`

## Results

Table from `reports/final/summary.md`: baseline, v1, v2 by quality, latency, and cost.
For primary metrics, report 95% confidence intervals (bootstrap); for version comparison — McNemar's test.

## Search separate from answer

Recall@k and MRR by systems; analysis of questions where the correct section was not retrieved.

## LLM-judge verification

How many answers were manually labeled, agreement and Cohen's κ between judge and humans, typical discrepancies.

## Error analysis

| Category | Count | Example (id) | Action taken |
|---|---|---|---|
| Parsing error | | | |
| Search miss | | | |
| Substance or concentration confused | | | |
| Hallucination | | | |
| False refusal | | | |
| Format error | | | |
| Tool error | | | |

## Security

Link to docs/threat_model.md and a "before / after" table.

## Conclusions
