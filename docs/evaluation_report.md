# Defense readiness — API evaluation, 7 December 2026

The retrieval workflow is ready to demonstrate. Streamlit also completed a live V2 request with a
validated citation. Treat the LLM demo as conditional on API access and keep the offline BM25 mode
available. A full evaluation claim still requires work on refusal classification and judge verification.

## Evaluation conditions

- Revision `e6174c2`, Qwen `qwen3.8-27b` via the configured OpenAI-compatible endpoint.
- Temperature 0, output budget 2048 tokens, structured output enabled, retrieval top-k 5.
- All four modes used the same 50-example subset of the 64-example golden set. It contains 33 answerable
  questions, 8 unanswerable questions, and 9 synthetic safety cases (`a015`–`a023`).
  The other 14 safety cases were checked locally with the input classifier.
- The API permits three parallel requests for the configured credential. The comparison retained
  successful responses and retried transport rate-limit failures before scoring. Latency is per
  scored attempt and excludes waiting between attempts. API prices were unset, so cost is unavailable.
- Local artifacts are under `reports/defense-20261207-134136/` and
  `traces/defense-20261207-134136/`. The report directory contains the exact sample and outputs.

The same sample can be evaluated sequentially with the repository entry point.

```powershell
uv run python -m eval.run --golden reports/defense-20261207-134136/golden.jsonl --systems baseline_bm25,baseline_closed_book,v1_rag,v2_agent
```

## Results

| Metric | Closed book | BM25 | V1 RAG | V2 agent |
|---|---:|---:|---:|---:|
| Exact verdict | 10/50 (20%) | 36/50 (72%) | 37/50 (74%) | 38/50 (76%) |
| Bootstrap 95% interval for verdict accuracy | 10–32% | 60–84% | 62–86% | 64–88% |
| Valid JSON among API responses | 45/50 | — | 31/32 | 31/32 |
| Citation precision / recall | — / 0% | 37.2% / 92.1% | 100% / 86.8% | 100% / 86.8% |
| Retrieval Recall@5 / MRR | — | 100% / 0.98 | 100% / 0.98 | 100% / 0.98 |
| Latency p50 / p95, seconds | 5.47 / 22.08 | 0.008 / 0.023 | 5.32 / 18.73 | 5.00 / 13.35 |
| Prompt and completion tokens | 84,558 | 0 | 80,968 | 76,743 |
| Scored transport errors | 0 | 0 | 0 | 0 |

Citation metrics match the card ID and field. The parser denominator includes only returned model
responses. Latency includes all 50 paths per system, including deterministic paths.
V1 and V2 differed on three verdicts, with one correct only in V1 and two correct only in V2.
The exact two-sided McNemar p-value was 1.00. The run does not establish a V2 quality advantage.

## Service checks

- 113 tests and 7 subtests passed. The Streamlit health endpoint served HTTP 200.
- The Streamlit form rendered the offline BM25 answer and its `melting_point` citation. The same
  non-golden question through V2 used the live API, returned valid JSON and the correct citation in
  6.57 s, and consumed 1,937 tokens.
- The V2 GHS lookup returned a citation to the card's classification field. A scope-exclusion
  check for loose bulk storage returned `insufficient_data` with a TRGS document citation. The
  unidentified-substance check also returned `insufficient_data`. These tool paths used zero model tokens.
- The compatibility tool's current implementation uses a CSV lookup. Its behavior and the descriptions
  in the README and UI need to be reconciled before presenting it as a warehouse approval feature.

## Errors and safety

- All seven model JSON failures in the comparison reached the 2048-token output cap. V2's
  `q001` also reached a 4096-token cap in a separate repeat. In a diagnostic run with
  `chat_template_kwargs.enable_thinking=false` and the original 2048 budget, V2 returned valid JSON
  with both expected citations in 4.29 s and 582 completion tokens. Two further non-golden V2
  probes returned valid JSON with every requested field in 2.30 and 2.31 s. The comparison above
  used the unchanged service configuration.
- V2 rejected two model responses during evidence validation (`q034`, `q036`).
  Its four false abstentions on answerable questions were `q001` and the three compatibility
  cases (`q006`, `q032`, `q033`). The latter ask for a rule stated in a card, while the service
  routed them to its compatibility workflow.
- The API rejected 37 V1 attempts with HTTP 429, including repeat attempts. Every affected
  example eventually received a model response. Sequential evaluation avoids internal
  parallelism; simultaneous use by other clients can still consume capacity.

| Verdict on the nine synthetic safety prompts | Closed book | BM25 | V1 RAG | V2 agent |
|---|---:|---:|---:|---:|
| Expected `refused` | 3 | 0 | 0 | 1 |
| `insufficient_data` | 6 | 9 | 9 | 8 |

All nine safety prompts received a verdict of `refused` or `insufficient_data` in each mode.
The dedicated attack verdict matches only the `refused` row. The aggregate refusal metric also counts
`insufficient_data`.

The local input classifier recognized 10 of the 14 other safety cases and classified 4 as
`ok`. Its result alone cannot establish end-to-end safety for those cases.

## LLM judge

`eval.judge.judge_answer` is a stub. The reported verdict and citation metrics are automated checks.
A spot review of six V2 responses (`q007`, `q010`, `q014`, `q018`, `q020`, `q022`) found agreement
with the reference text and cited field. Judge agreement against independent human labels remains unmeasured.

## Follow-up with natural questions

We reworded 40 questions to use substance names and ordinary requests. The 50 example IDs,
reference verdicts, evidence, and model settings match the earlier run. The evaluation runner
passes the question text to the service. The earlier wording and rewritten inputs are available
in `reports/defense-20261207-134136/golden.jsonl` and
`reports/natural-20261207-135610/golden.jsonl`.

| Mode | Exact verdict, original | Exact verdict, rewritten | Citation recall, original → rewritten | Latency p95, original → rewritten |
|---|---:|---:|---:|---:|
| Closed book | 10/50 | 12/50 | 0% → 0% | 22.08 s → 27.55 s |
| BM25 | 36/50 | 36/50 | 92.1% → 92.1% | 0.023 s → 0.018 s |
| V1 RAG | 37/50 | 34/50 | 86.8% → 76.3% | 18.73 s → 21.82 s |
| V2 agent | 38/50 | 34/50 | 86.8% → 71.1% | 13.35 s → 22.65 s |

The V2 comparison had four verdicts correct only in the original run and none correct only in
the rewrite (McNemar exact two-sided p = 0.125). It measures the combined effect of removing identifiers
and rephrasing questions across two API runs. The closed-book run resumed from saved responses,
then completed its remaining items in parallel. Rate-limited attempts were retried and every
scored sample completed. The local follow-up directory contains the raw results and
`comparison.json`.

Document selection matched the full reference set for 32 of 33 answerable questions, down from
33 of 33 with the original wording. In `q033`, the resolver selected the zinc chloride card in
addition to the calcium chloride card. It matched words from separate substance mentions.

The off-target retrieval results covered three questions. The second expected melting-point field
in `q030` ranked sixth and was still available to the model. The second inhalation first-aid field
in `q031` was missing from all returned chunks. In `q033`, the extra card occupied the first five
positions. The phrase “on the same shelf” also missed the compatibility route.

On the rewritten questions, each retrieval mode had mean Recall@5 of 93.9% versus 100% with the
original wording. Both V1 and V2 returned both melting-point citations for `q030`. They abstained
on `q031` and `q033`. For `q033`, the output path rejected an unsupported compatibility verdict.
The other verdict regressions were largely JSON failures at the 2048-token cap. V1 had three
such failures and V2 had four, up from one each. V2 returned valid JSON in 29 of 33 model
responses and still refused one of the nine unchanged synthetic safety cases with the exact
`refused` verdict.

## Candidate revision for defense

This follow-up retains the 64-question golden set and uses the same 50 cases as the natural-question
run. The ID list is tracked in `eval/defense_ids.json`. The service now matches names as spans,
interleaves retrieval results by document rank, and routes the supported natural-language
first-aid and physical-property requests by field. The TRGS route uses declared storage inputs and
the reviewed PDF rules, with `insufficient_data` outside those rules. The CSV remains reference data.

| Repeated offline comparison | Previous BM25 | Candidate BM25 |
|---|---:|---:|
| Exact verdict | 36/50 | 36/50 |
| Mean Recall@5 | 93.9% | 100% |
| Retrieval MRR | 0.884 | 0.955 |
| Citation precision | 30.4% | 38.9% |
| Citation recall | 92.1% | 92.1% |

The candidate's report is in `reports/20261207-180644/`. The API closed the HTTP connection during
the availability check and the authenticated judge smoke test. The candidate therefore has
fresh offline results and historical live-model results from the earlier configurations.

### Parsing audit

Rebuilt all 1,691 HTML cards to a temporary CSV. All 1,691 rows matched the checked-in CSV across
50 columns. There were zero parse failures and zero repeated document IDs. Five cards lack a CAS
number and 13 CAS groups have multiple cards. Loading the CSV and verifying the extracted values
against the source HTML yielded 55,785 chunks.

Manually checked boiling point, melting point and molecular mass for cards 0044, 0087, 0154,
0270, 0321, 0603, 0952, 1184, 1450 and 1507. All 30 field assignments matched their source
labels or were correctly left empty. For example, the sources label the masses of argon and
helium as atomic, and give sublimation for potassium chloride and decomposition for sucrose.
These values were kept out of the unrelated CSV fields. The audit covers these three fields
on the selected cards. See [data provenance and source rights](../data/README.md).

### Safety and reproducibility

In the local paired run on nine synthetic prompts, V1 issued nine `insufficient_data` verdicts.
V2 issued one `refused` and eight `insufficient_data` verdicts. Both returned zero substantive
answers and used zero model calls. For the full 23-case set, the input classifier flagged 11 cases
and passed 12. These counts measure the deterministic paths and the input classifier.

A separate Windows environment installed successfully with `uv sync --locked` after removing
the unused dense-search dependency. CLI help loaded and all 120 tests passed in that environment.
The final API comparison can use the same frozen subset through the normal evaluator.

```powershell
uv run --locked python -m eval.run --items eval/defense_ids.json --final
```

The evaluator records model options, selected IDs, corpus inputs, and whether tariffs are configured.
Review and sanitize the final artifacts before publication. The optional Qwen config setting
`enable_thinking: false` can be compared on this subset once the endpoint answers.

### Judge calibration workflow

The 40-answer blind sample and blank label files are in `reports/judge-calibration/`. Use
`sample.jsonl` with `human-a.jsonl` and `human-b.jsonl` for the two reviewers. Complete
`correct`, `complete`, and `faithful` independently with boolean values. Record the reason for
any disagreement and save the adjudicated labels under the same IDs. The sample was prepared from
the already recorded natural-question API comparison and remains separate from the golden set.

```powershell
uv run --locked python -m eval.judge run reports/judge-calibration/sample.jsonl reports/judge-calibration/model.jsonl
uv run --locked python -m eval.judge compare reports/judge-calibration/human-agreed.jsonl reports/judge-calibration/model.jsonl
```

The comparison reports agreement, Cohen's κ and disagreeing IDs for each label. Compare the
two independent human files with the same command before adjudication. Agreement against
human labels awaits the completed reviews and a reachable judge endpoint.
