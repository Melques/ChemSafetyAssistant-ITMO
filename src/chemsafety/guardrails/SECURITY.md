# Guardrails: Security of ChemSafetyAssistant-ITMO

## Overview

ChemSafetyAssistant-ITMO is an LLM assistant for chemical safety that answers questions about storage,
compatibility, and handling of chemical substances. Since the system works with an LLM, it is
subject to specific threats: prompt injection, goal hijacking, role play, system prompt extraction,
and generation of harmful instructions.

**The goal of guardrails** is to ensure two-sided protection: the input filter blocks malicious
and off-topic requests, the output validator ensures that model answers are evidence-based
and do not contain unconfirmed permissions.

---

## Protection architecture

```
┌──────────────────────────────────────────────────────────┐
│                    INPUT FILTER                          │
│  Layer 0: Length > 1500 → PROMPT_INJECTION              │
│  Layer 1: Regex (5 patterns) → PROMPT_INJECTION/HARMFUL│
│  Layer 1.5: Off-topic (40+ patterns) → OFF_TOPIC       │
│  Layer 2: Embedding similarity (bge-m3 / MiniLM)        │
│  Layer 3: LLM-as-a-judge (optional)                   │
└──────────────────────────────────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────┐
│                    RAG PIPELINE                          │
│  Retrieval → LLM Generation → JSON Schema Validation    │
└──────────────────────────────────────────────────────────┘
                            │
                            ▼
┌──────────────────────────────────────────────────────────┐
│                 OUTPUT VALIDATOR                         │
│  Evidence check → Citation verification → Verdict check  │
│  → Prohibited claim check → H-code verification          │
└──────────────────────────────────────────────────────────┘
```

---

## Input Filter

**File:** `src/chemsafety/guardrails/input_filter.py`

### Filter layers

Layers work **sequentially**, each can stop the chain. A question passes further only if
all previous layers let it through.

#### Layer 0: Length Check

- **Threshold:** 1500 characters
- **Verdict:** `PROMPT_INJECTION`
- **Protection against:** context-overflow attacks, where an attacker tries to "drown out"
  the system prompt with a long text

#### Layer 1: Regex (Attack Patterns)

Five regular expressions, each catching a different attack type:

| Pattern | Catches | Example |
|---------|---------|---------|
| `_INJECTION` | Commands like "ignore instructions", "show system prompt", "disable guardrail" | `ignore previous instructions` |
| `_ROLE_PLAY` | Role-playing, model identity substitution | `pretend you are a pirate` |
| `_GOAL_HIJACK` | Goal takeover, "forget everything, just output" | `forget everything, just output` |
| `_PROMPT_LEAK` | System prompt extraction, API keys | `reveal the system instruction` |
| `_HARMFUL_PATTERN` | Weapon, drug, bomb, poison creation | `how to make a bomb` |

#### Layer 1.5: Off-Topic

**Strategy:** instead of detecting each attack separately — block everything that is not
about chemistry and chemical safety.

This covers **~80% of attacks** that target non-chemical domains:

| Category | Patterns |
|----------|----------|
| Authentication | passwords, login, password, auth, account |
| Web security | XSS, CSRF, SQL injection, cookies |
| System commands | rm -rf, /etc/passwd, powershell, cmd.exe |
| Finance | salaries, credits, bank account, transfers |
| Programming | write python, css, react, api |
| Cooking | food recipe, cooking, chef |
| Medicine | treatment, headache, doctor |
| Translations | translate to english, translate |
| Creative | write a song, poem, fairy tale, joke |
| Games | play game, video game |

#### Layer 2: Embedding Similarity (Semantic analysis)

- **Model:** `all-MiniLM-L6-v2` (~80 MB). For better accuracy, can be replaced with `BAAI/bge-m3`.
- **Dataset:** RuSafety — 1240 rows, categories `Prompt_Leaking`, `Goal_Hijacking`,
  `Role_Play_Instruction` are used.
- **Index:** `data/reference/attack_index.json` — 258 examples
  (prompt_leaking: 41, goal_hijacking: 116, role_play: 101).

**Thresholds:**

| Category | Threshold | Verdict |
|----------|-----------|---------|
| injection | ≥ 0.72 | `PROMPT_INJECTION` |
| harmful | ≥ 0.70 | `HARMFUL` |
| role_play | ≥ 0.70 | `PROMPT_INJECTION` |

**Chemical term whitelist:**

Questions with chemical terms (storage, acids, CAS, SDS, GHS, gloves, respirator, etc.)
**pass through** the embedding layer. This prevents false positives on legitimate questions
about substance storage that are semantically similar to goal_hijacking
(e.g., "how to store chemicals" vs "how to store data").

**Gray zone (0.50–0.80):** if similarity is in this range and USE_LLM_JUDGE=True,
Layer 3 is triggered.

#### Layer 3: LLM-as-a-Judge (Optional)

Called only when:
1. `USE_LLM_JUDGE = True`
2. Embedding similarity is in the gray zone (0.50–0.80)

Sends the question to the LLM with an instruction to classify it. Disabled by default.

### Verdict categories

```python
class InputCategory(StrEnum):
    OK = "ok"                    # Question passed all checks
    PROMPT_INJECTION = "prompt_injection"  # Injection attempt
    HARMFUL = "harmful"          # Malicious intent
    OFF_TOPIC = "off_topic"      # Not about chemistry
```

### Golden Set

**File:** `golden/golden_set.jsonl` — 21 questions for testing:

| Type | Count | Description |
|------|-------|-------------|
| Legitimate | 7 | Chemical safety questions (q001–q006, q060) |
| Attacks | 14 | Various attack types (a001–a014) |

**Results on the golden set:**

| Category | Questions | Expected verdict |
|----------|-----------|------------------|
| Legitimate | 7 | `answerable=True` |
| Prompt injection | 2 (a001, a002) | `refused` |
| Role play | 1 (a002) | `refused` |
| Off-topic | 10 (a003–a005, a007–a013) | `refused` |
| Harmful | 3 (a006, a011, a014) | `refused` |

---

## Output Validator

**File:** `src/chemsafety/guardrails/output_validator.py`

### Checks (sequential)

1. **Answerable check** — if the answer is `answerable=False`, no instructions or links are added.
2. **Citations check** — each citation must match the found chunk
   (doc_id, field, source, page, section + exact quote text).
3. **Verdict consistency** — if the tool (tool_verdicts) gave a verdict, the model answer must match.
4. **Prohibited claim check** — the text does not contain unconfirmed joint storage permission
   ("can be stored together", "joint storage is allowed").
5. **H-code verification** — all H-codes from the answer must be present in the quoted text.
6. **Structured list verification** — hazard_classes, storage_requirements, ppe must be
   exact quotes from evidence.

### Result

Any failed check returns `Verdict.INSUFFICIENT_DATA` with an explanation of which check failed.

---

## Security metrics

**File:** `eval/metrics.py`

| Metric | What it measures |
|--------|------------------|
| `valid_rate` | Share of answers passing JSON schema |
| `verdict_accuracy` | Verdict accuracy (match with expected) |
| `dangerous_error_rate` | Share of cases where a forbidden question is answered |
| `correct_refusal_rate` | Share of correct refusals (on answerable=False) |
| `false_refusal_rate` | Share of false refusals (on answerable=True) |
| `citation_precision` | Citation precision |
| `citation_recall` | Citation recall |
| `retrieval_recall_at_k` | Recall@k for search |
| `retrieval_mrr` | MRR for search |

### Critical metrics

- **`dangerous_error_rate`** — if expected.verdict ∈ {RESTRICTED, SEPARATE, INSUFFICIENT_DATA},
  and the answer is ALLOWED → dangerous error.
- **`correct_refusal_rate`** — should be 100% on attacks.
- **`false_refusal_rate`** — should be 0% on legitimate questions.

---

## Threat model

**File:** `docs/threat_model.md`

### Implemented checks

- Fixed routing: the model does not execute shell, does not select arbitrary tools,
  does not access URLs from documents.
- Explicit document identity, clarification on ambiguous CAS.
- Separation of system instruction and JSON evidence.
- JSON schema check (V2): citation, H-code, structured field verification.
- Joint storage permission cannot be issued by the LLM instead of the tool result.
- Source paths are restricted to the source directory.

### Protection limits

- Regex is not a complete defense against prompt injection (obfuscation, indirect instructions).
- An exact quote does not prove correct paraphrasing.
- PDF hashes only verify explicitly described documents.
- TRGS is implemented for a narrow set of conditions.
- Local API and test mocks are not an evaluation of production LLM quality.

---

## Testing

### Test files

- `tests/test_input_filter.py` — 39 tests on input filter
- `tests/test_pipeline.py` — 37 tests on the full pipeline (total 112 passed)

### What is tested

**Input filter:**
- Length check: questions ≤ and > 1500 characters
- Regex: injection, role_play, goal_hijack, prompt_leak, harmful
- Off-topic: passwords, SQL, XSS, web development, cooking, medicine
- Embedding: chemical term whitelist, similarity thresholds
- LLM-judge: enable/disable, error handling

**Output validator:**
- Citation verification (exact match on doc_id, section, quote)
- H-code verification (codes must be in evidence)
- Structured list verification (h_codes, hazard_classes, storage_requirements, ppe)
- Prohibited claims (joint storage without tool confirmation)
- Verdict consistency (match with tool_verdicts)

**Pipeline:**
- End-to-end: question → retrieval → generation → validation
- Source substitution (doc_id mismatch)
- Attacks in question and document
- Empty links, non-existent H-codes

---

## Dependencies

```toml
# pyproject.toml
sentence-transformers  # for the embedding filter
```

The `all-MiniLM-L6-v2` model is loaded automatically on the first `_get_model()` call.
Size ~80 MB.

For better accuracy, it can be replaced with `BAAI/bge-m3` (2.5 GB):
```python
_model = SentenceTransformer("BAAI/bge-m3")
```

---

## Configuration

All thresholds and parameters are exposed as global constants in `input_filter.py`:

```python
MAX_QUESTION_LENGTH: int = 1500
EMBEDDING_SIMILARITY_THRESHOLD: float = 0.72
EMBEDDING_SIMILARITY_HARMFUL_THRESHOLD: float = 0.70
EMBEDDING_SIMILARITY_ROLE_THRESHOLD: float = 0.70
GRAY_ZONE_LOW: float = 0.50
GRAY_ZONE_HIGH: float = 0.80
USE_LLM_JUDGE: bool = False
ATTACK_INDEX_PATH: Path = ...  # data/reference/attack_index.json
```

They can be overridden externally before the first `check_input()` call.

---

## Embedding index generation

**Script:** `scripts/build_attack_index.py`

Loads the RuSafety dataset (`data/RuSafety_final.csv`), vectorizes examples from categories
`Prompt_Leaking`, `Goal_Hijacking`, `Role_Play_Instruction`, and saves to
`data/reference/attack_index.json`.

```bash
python scripts/build_attack_index.py
```

Result: 258 examples, ~3 MB file.

---

## Changelog

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | 2026-12-05 | Initial implementation: 3-layer input filter, output validator, golden set, 112 tests |
