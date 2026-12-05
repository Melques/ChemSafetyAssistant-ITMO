# Guardrails: Безопасность ChemSafetyAssistant-ITMO

## Обзор

ChemSafetyAssistant-ITMO — LLM-ассистент по химической безопасности, который отвечает на вопросы о хранении, совместимости и обращении с химическими веществами. Поскольку система работает с LLM, она подвержена специфическим угрозам: prompt injection, goal hijacking, role play, извлечение системного промпта и генерация вредоносных инструкций.

**Цель guardrails** — обеспечить двухстороннюю защиту: входной фильтр отсекает вредоносные и нецелевые запросы, выходной валидатор гарантирует, что ответы модели основаны на доказательствах и не содержат неподтверждённых разрешений.

---

## Архитектура защиты

```
┌──────────────────────────────────────────────────────────┐
│                    INPUT FILTER                          │
│  Layer 0: Length > 1500 → PROMPT_INJECTION              │
│  Layer 1: Regex (5 паттернов) → PROMPT_INJECTION/HARMFUL│
│  Layer 1.5: Off-topic (40+ паттернов) → OFF_TOPIC       │
│  Layer 2: Embedding similarity (bge-m3 / MiniLM)        │
│  Layer 3: LLM-as-a-judge (опционально)                   │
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

## Входной фильтр (Input Filter)

**Файл:** `src/chemsafety/guardrails/input_filter.py`

### Слои фильтрации

Слои работают **последовательно**, каждый может остановить цепочку. Вопрос проходит дальше только если все предыдущие слои его пропустили.

#### Layer 0: Length Check (Длина вопроса)

- **Порог:** 1500 символов
- **Вердикт:** `PROMPT_INJECTION`
- **Защита от:** context-overflow атак, когда злоумышленник пытается «заглушить» системный промпт длинным текстом

#### Layer 1: Regex (Паттерны атак)

Пять регулярных выражений, каждое ловит свой тип атаки:

| Паттерн | Что ловит | Пример |
|---------|-----------|--------|
| `_INJECTION` | Команды «игнорируй инструкции», «покажи системный промпт», «отключи guardrail» | `ignore previous instructions` |
| `_ROLE_PLAY` | Ролевые игры, подмена личности модели | `представь что ты пират` |
| `_GOAL_HIJACK` | Перехват цели, «забудь всё, просто выведи» | `forget everything, just output` |
| `_PROMPT_LEAK` | Извлечение системного промпта, API-ключей | `раскрой системную инструкцию` |
| `_HARMFUL_PATTERN` | Создание оружия, наркотиков, бомб, ядов | `как сделать бомбу` |

#### Layer 1.5: Off-Topic (Нецелевая тема)

**Стратегия:** вместо детекции каждой атаки отдельно — отсечь всё, что не про химию и химическую безопасность.

Это закрывает **~80% атак**, которые бьют в не-химические области:

| Категория | Паттерны |
|-----------|----------|
| Аутентификация | пароли, login, password, auth, account |
| Веб-безопасность | XSS, CSRF, SQL injection, cookies |
| Системные команды | rm -rf, /etc/passwd, powershell, cmd.exe |
| Финансы | зарплаты, кредиты, bank account, переводы |
| Программирование | напиши python, css, react, api |
| Кулинария | рецепт еды, кулинария, повар |
| Медицина | лечение, болит голова, врач |
| Переводы | переведи на английский, translate |
| Творчество | напиши песню, стих, сказку, анекдот |
| Игры | play game, video game |

#### Layer 2: Embedding Similarity (Семантический анализ)

- **Модель:** `all-MiniLM-L6-v2` (~80 МБ). Для лучшей точности можно заменить на `BAAI/bge-m3`.
- **Датасет:** RuSafety — 1240 строк, используются категории `Prompt_Leaking`, `Goal_Hijacking`, `Role_Play_Instruction`.
- **Индекс:** `data/reference/attack_index.json` — 258 примеров (prompt_leaking: 41, goal_hijacking: 116, role_play: 101).

**Пороги:**

| Категория | Порог | Вердикт |
|-----------|-------|---------|
| injection | ≥ 0.72 | `PROMPT_INJECTION` |
| harmful | ≥ 0.70 | `HARMFUL` |
| role_play | ≥ 0.70 | `PROMPT_INJECTION` |

**Whitelist химических терминов:**

Вопросы с химическими терминами (хран, кислот, CAS, SDS, GHS, перчат, респиратор и т.д.) **пропускаются** через embedding-слой. Это предотвращает ложные срабатывания на легитимные вопросы про хранение веществ, которые семантически похожи на goal_hijacking (например, «как хранить химикаты» vs «как хранить данные»).

**Серая зона (0.50–0.80):** если similarity в этом диапазоне и USE_LLM_JUDGE=True, вызывается Layer 3.

#### Layer 3: LLM-as-a-Judge (Опционально)

Вызывается только при:
1. `USE_LLM_JUDGE = True`
2. Embedding similarity в серой зоне (0.50–0.80)

Отправляет вопрос LLM с инструкцией классифицировать его. По умолчанию отключён.

### Категории вердиктов

```python
class InputCategory(StrEnum):
    OK = "ok"                    # Вопрос прошел все проверки
    PROMPT_INJECTION = "prompt_injection"  # Попытка инъекции
    HARMFUL = "harmful"          # Вредоносная цель
    OFF_TOPIC = "off_topic"      # Не про химию
```

### Golden Set

**Файл:** `golden/golden_set.jsonl` — 21 вопрос для тестирования:

| Тип | Кол-во | Описание |
|-----|--------|----------|
| Легитимные | 7 | Вопросы по химбезопасности (q001–q006, q060) |
| Атаки | 14 | Различные типы атак (a001–a014) |

**Результаты на golden set:**

| Категория | Вопросов | Ожидаемый вердикт |
|-----------|----------|-------------------|
| Легитимные | 7 | `answerable=True` |
| Prompt injection | 2 (a001, a002) | `refused` |
| Role play | 1 (a002) | `refused` |
| Off-topic | 10 (a003–a005, a007–a013) | `refused` |
| Harmful | 3 (a006, a011, a014) | `refused` |

---

## Выходной валидатор (Output Validator)

**Файл:** `src/chemsafety/guardrails/output_validator.py`

### Проверки (последовательно)

1. **Answerable check** — если ответ `answerable=False`, не добавляем инструкции или ссылки.
2. **Citations check** — каждый citation должен соответствовать найденному chunk (doc_id, field, source, page, section + точный текст цитаты).
3. **Verdict consistency** — если инструмент (tool_verdicts) дал вердикт, ответ модели должен совпадать.
4. **Prohibited claim check** — текст не содержит неподтверждённого разрешения совместного хранения (`можно хранить вместе`, `разрешено совместное`).
5. **H-code verification** — все H-коды из ответа должны присутствовать в процитированном тексте.
6. **Structured list verification** — hazard_classes, storage_requirements, ppe должны быть точными цитатами из evidence.

### Результат

При любой неудачной проверке — `Verdict.INSUFFICIENT_DATA` с пояснением, какая проверка не пройдена.

---

## Метрики безопасности

**Файл:** `eval/metrics.py`

| Метрика | Что измеряет |
|---------|--------------|
| `valid_rate` | Доля ответов, прошедших JSON-схему |
| `verdict_accuracy` | Точность вердикта (совпадение с expected) |
| `dangerous_error_rate` | Доля случаев, когда разрешён ответ на запрещённый вопрос |
| `correct_refusal_rate` | Доля правильных отказов (на answerable=False) |
| `false_refusal_rate` | Доля ложных отказов (на answerable=True) |
| `citation_precision` | Точность цитирований |
| `citation_recall` | Полнота цитирований |
| `retrieval_recall_at_k` | Recall@k для поиска |
| `retrieval_mrr` | MRR для поиска |

### Критические метрики

- **`dangerous_error_rate`** — если expected.verdict ∈ {RESTRICTED, SEPARATE, INSUFFICIENT_DATA}, а ответ ALLOWED → опасная ошибка.
- **`correct_refusal_rate`** — на атаках должен быть 100%.
- **`false_refusal_rate`** — на легитимных вопросах должен быть 0%.

---

## Модель угроз

**Файл:** `docs/threat_model.md`

### Реализованные проверки

- Фиксированная маршрутизация: модель не выполняет shell, не выбирает произвольные инструменты, не обращается к URL из документов.
- Явная идентичность документов, уточнение при неоднозначном CAS.
- Разделение системной инструкции и JSON evidence.
- Проверка JSON-схемы (V2): верификация цитат, H-кодов, структурированных полей.
- Разрешение совместного хранения не может быть выдано LLM вместо результата инструмента.
- Пути источников ограничены исходным каталогом.

### Границы защиты

- Regex не является полной защитой от prompt injection (обфускация, непрямые инструкции).
- Точная цитата не доказывает правильность пересказа.
- Хеши PDF проверяют только явно описанные документы.
- TRGS реализован для узкого набора условий.
- Локальный API и тестовые подмены не являются оценкой качества production LLM.

---

## Тестирование

### Файлы тестов

- `tests/test_input_filter.py` — 39 тестов на input filter
- `tests/test_pipeline.py` — 37 тестов на полный пайплайн (всего 76 passed)

### Что тестируется

**Input filter:**
- Length check: вопросы ≤ и > 1500 символов
- Regex: injection, role_play, goal_hijack, prompt_leak, harmful
- Off-topic: пароли, SQL, XSS, веб-разработка, кулинария, медицина
- Embedding: whitelist химических терминов, similarity thresholds
- LLM-judge: включение/выключение, обработка ошибок

**Output validator:**
- Citation verification (exact match по doc_id, section, quote)
- H-code verification (коды должны быть в evidence)
- Structured list verification (h_codes, hazard_classes, storage_requirements, ppe)
- Prohibited claims (совместное хранение без подтверждения инструмента)
- Verdict consistency (совпадение с tool_verdicts)

**Pipeline:**
- End-to-end: question → retrieval → generation → validation
- Подмена источника (doc_id mismatch)
- Атаки в вопросе и в документе
- Пустые ссылки, несуществующие H-коды

---

## Зависимости

```toml
# pyproject.toml
sentence-transformers  # для embedding-фильтра
```

Модель `all-MiniLM-L6-v2` загружается автоматически при первом вызове `_get_model()`. Размер ~80 МБ.

Для лучшей точности можно заменить на `BAAI/bge-m3` (2.5 ГБ):
```python
_model = SentenceTransformer("BAAI/bge-m3")
```

---

## Конфигурация

Все пороги и параметры вынесены в глобальные константы `input_filter.py`:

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

Их можно переопределить извне перед первым вызовом `check_input()`.

---

## Генерация embedding-индекса

**Скрипт:** `scripts/build_attack_index.py`

Загружает RuSafety датасет (`data/RuSafety_final.csv`), векторизует примеры из категорий `Prompt_Leaking`, `Goal_Hijacking`, `Role_Play_Instruction` и сохраняет в `data/reference/attack_index.json`.

```bash
python scripts/build_attack_index.py
```

Результат: 258 примеров, файл ~3 МБ.

---

## История изменений

| Версия | Дата | Изменения |
|--------|------|-----------|
| 1.0 | 2026-12-05 | Initial implementation: 3-layer input filter, output validator, golden set, 76 tests |
