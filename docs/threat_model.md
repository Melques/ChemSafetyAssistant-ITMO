# Pipeline checks and their limits

## Implemented

- Fixed routing: the model does not execute shell commands, does not select arbitrary tools,
  does not access URLs from documents, and does not write warehouse data.
- Explicit document identity, clarification on ambiguous CAS and unknown substances.
- Separation of system instruction and JSON evidence. V2 detects some explicit instruction
  substitution attempts in the question/document and excludes such chunks before generation.
- JSON schema validation. V2 verifies the locator and exact text of each citation against
  found chunks, requires citations for answers, and rejects fabricated H-codes/structured recommendations.
- Joint storage permission cannot be issued by the LLM instead of the tool result.
  Unconfirmed TRGS conditions and missing data do not turn into permission.
- Source paths are restricted to the source directory. CSV is verified against HTML text;
  source substitution is detected on load. The pinned TRGS rule checks the PDF hash.
- The UI displays the document/answer as plain text, does not execute source HTML.

## Pre-/post-V2 checks

`tests/test_pipeline.py` contains separate synthetic documents and a fake LLM.
On identical fabricated text, V1 preserves the answer, V2 returns insufficient_data.
It also tests source/doc_id substitution, empty links, non-existent H-codes,
unconfirmed PPE, verdict escalation to allowed, attacks in documents and questions.
`tests/test_llm_transport.py` checks the real client via mock HTTP transport:
JSON Schema, API response parsing, tokens, cost, and trace writing without API keys.
These are functional checks, not results of an attack on a real model.

## Limitations

- Regex-based instruction search is not a complete defense against prompt injection.
  Obfuscation, indirect instructions, and semantic attacks may bypass the filter.
- The presence of an exact quote does not prove correct paraphrasing, document applicability
  to a product, or recommendation completeness. A separate real model evaluation and human review are needed.
- Authenticity of uploaded documents and correctness of chemical information are not proven by hashes.
- Source classes entered by the user are declarations, not automatically verified classifications.
- The TRGS tool checks the documented historical rules against declared storage inputs.
  The caller is responsible for verifying their class sources, scope and risk assessment.
- A local API and test mocks cannot be used to make claims about the course LLM's quality.

The current golden set contains 64 examples, including 23 attack cases. Its examples are held out from prompts.
See [the evaluation report](evaluation_report.md) for the measured API and local subsets.
