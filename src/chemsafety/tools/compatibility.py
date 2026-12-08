"""Conservative evaluation of the reviewed historical TRGS 510 rules."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from chemsafety.config import ROOT
from chemsafety.corpus import Corpus, sha256
from chemsafety.schemas import Citation, Verdict
from chemsafety.tools import ToolError

RULE_VERSION = "TRGS-510-2013-amended-2014-11-19:reviewed-v1"
CARD_RULE_VERSION = "ICSC-storage:reviewed-v1"
SOURCE = "data/raw/TRGS-510_EN_2014-11.pdf"
SOURCE_HASH = "fb579a16f19c46a68d5549723e22e30ef514c38496e2dee73ede9ce0e4ff0bb4"
JOINT_STORAGE_RISK_QUOTE = (
    "must also not \nbe stored jointly if this can cause a substantial increase in risk."
)
VALID_CLASSES = {
    "1",
    "2A",
    "2B",
    "3",
    "4.1A",
    "4.1B",
    "4.2",
    "4.3",
    "5.1A",
    "5.1B",
    "5.1C",
    "5.2",
    "6.1A",
    "6.1B",
    "6.1C",
    "6.1D",
    "6.2",
    "7",
    "8A",
    "8B",
    "10",
    "11",
    "12",
    "13",
}

FLAMMABLE_LIQUID_LABEL = "Легковоспламеняющаяся жидкость и пар"


class CheckCompatibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    storage_class_a: str | None = None
    storage_class_b: str | None = None
    class_source_a: str | None = None
    class_source_b: str | None = None
    storage_mode: Literal["unknown", "non_stationary_containers", "loose_bulk"] = "unknown"
    total_quantity_kg: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    # Caller must confirm ordinary warehousing (not production/use/transport
    # staging) and that exclusions in §1(4), §7.1(10–11) do not apply.
    warehouse_scope_confirmed: bool = False
    substantial_risk_increase_confirmed: bool = False
    risk_assessment_source: str | None = None
    assessment_doc_ids: list[str] = Field(default_factory=list, max_length=2)


class CheckCompatibilityOutput(BaseModel):
    verdict: Literal[Verdict.ALLOWED, Verdict.RESTRICTED, Verdict.SEPARATE, Verdict.INSUFFICIENT_DATA]
    rule_source: str
    rule_version: str = RULE_VERSION
    note: str
    missing_inputs: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)


CARD_SEPARATION_RULES = (
    (
        re.compile(
            r"Отдельно от горючих веществ(?: и восстановителей"
            r"|, восстановителей и несовместимых метераилов)?\."
        ),
        FLAMMABLE_LIQUID_LABEL,
    ),
    (
        re.compile(r"Отдельно от сильных окислителей(?: и пищевых продуктов и кормов)?\."),
        "Может вызвать пожар или взрыв; сильный окислитель",
    ),
)


def check_card_separation(corpus: Corpus, doc_ids: list[str]) -> CheckCompatibilityOutput | None:
    """Join an explicit storage instruction with a verified label in the other card."""
    a, b = doc_ids
    for storage_id, label_id in ((a, b), (b, a)):
        storage_row, label_row = corpus.records[storage_id], corpus.records[label_id]
        labels = label_row["classification_and_labelling"].splitlines()
        sentences = re.split(r"(?<=\.)\s+", storage_row["storage"])
        for pattern, label in CARD_SEPARATION_RULES:
            if label not in labels:
                continue
            instruction = next((s for s in sentences if pattern.fullmatch(s)), None)
            if not instruction:
                continue
            return CheckCompatibilityOutput(
                verdict=Verdict.SEPARATE,
                rule_source=storage_row["source"],
                rule_version=CARD_RULE_VERSION,
                note=(
                    f"Храните отдельно. Карточка ICSC {storage_row['icsc_number']} указывает: "
                    f"«{instruction}» Карточка ICSC {label_row['icsc_number']} "
                    f"подтверждает соответствующую маркировку: «{label}»."
                ),
                citations=[
                    Citation(
                        doc_id=storage_id, field="storage", source=storage_row["source"], quote=instruction,
                    ),
                    Citation(
                        doc_id=label_id, field="classification_and_labelling", source=label_row["source"],
                        quote=label,
                    ),
                ],
            )
    return None


def check_compatibility(
    inp: CheckCompatibilityInput,
    *,
    source_path: Path | None = None,
) -> CheckCompatibilityOutput | ToolError:
    """Use explicit storage inputs and cite the exact reviewed rule."""
    for value in (inp.storage_class_a, inp.storage_class_b):
        if value is not None and value not in VALID_CLASSES:
            return ToolError(code="invalid_input", message=f"Unsupported storage class: {value}")

    # Apply the scope exclusion before validating the storage classes.
    if inp.storage_mode == "loose_bulk":
        path = source_path or ROOT / SOURCE
        if not path.is_file() or sha256(path) != SOURCE_HASH:
            return ToolError(code="unavailable", message="The version-pinned rule PDF is missing or changed")
        return CheckCompatibilityOutput(
            verdict=Verdict.INSUFFICIENT_DATA,
            rule_source=SOURCE,
            note="Хранение навалом исключено из области применения этой редакции TRGS 510 "
            "(§1(4), пункт 3). По ней нельзя вынести решение о совместном хранении.",
            citations=[
                Citation(
                    doc_id=RULE_VERSION,
                    field="scope:1(4):3",
                    page=5,
                    source=SOURCE,
                    quote="to bulk materials stored in bulk,",
                )
            ],
        )

    missing = [
        key
        for key in ("storage_class_a", "storage_class_b", "class_source_a", "class_source_b")
        if not getattr(inp, key) or not str(getattr(inp, key)).strip()
    ]
    if inp.storage_mode == "unknown":
        missing.append("storage_mode")

    if not inp.warehouse_scope_confirmed:
        missing.append("warehouse_scope_confirmed")
    quantity = inp.total_quantity_kg
    if quantity is None:
        missing.append("total_quantity_kg")
    if inp.substantial_risk_increase_confirmed:
        if not inp.risk_assessment_source or not inp.risk_assessment_source.strip():
            missing.append("risk_assessment_source")
        if len(set(inp.assessment_doc_ids)) != 2:
            missing.append("assessment_doc_ids")
    if missing:
        note = "Для проверки нужны подтверждённые данные."
        citations = []
        if inp.storage_class_a == inp.storage_class_b == "3" and not any(
            key.startswith("class_source_") for key in missing
        ):
            path = source_path or ROOT / SOURCE
            if path.is_file() and sha256(path) == SOURCE_HASH:
                note = (
                    "У обоих веществ LGK 3. По §7.1(8) TRGS 510 даже для одного класса "
                    "нельзя хранить вещества вместе, если это существенно увеличивает риск. "
                    "Уточните фактические условия хранения."
                )
                citations = [
                    Citation(
                        doc_id=RULE_VERSION,
                        field="joint_storage:7.1(8)",
                        source=SOURCE,
                        page=23,
                        quote=JOINT_STORAGE_RISK_QUOTE,
                    ),
                ]
        return CheckCompatibilityOutput(
            verdict=Verdict.INSUFFICIENT_DATA,
            rule_source=SOURCE,
            missing_inputs=missing,
            note=note,
            citations=citations,
        )

    if (
        inp.substantial_risk_increase_confirmed
        and {inp.storage_class_a, inp.storage_class_b} <= {"3", "5.1B"}
        and quantity is not None
        and quantity > 200
    ):
        path = source_path or ROOT / SOURCE
        if not path.is_file() or sha256(path) != SOURCE_HASH:
            return ToolError(code="unavailable", message="The pinned rule PDF is missing or changed")
        return CheckCompatibilityOutput(
            verdict=Verdict.SEPARATE,
            rule_source=SOURCE,
            note="При заявленных условиях и уже подтверждённом оценкой риска существенном увеличении "
            "опасности совместное хранение не допускается по §7.1(8) закреплённой редакции "
            "TRGS 510 (2013/2014). Порог применения раздела 7 — более 200 кг. "
            "Риск указан пользователем со ссылкой на оценку, а не вычислен из названий веществ.",
            citations=[
                Citation(
                    doc_id=RULE_VERSION,
                    field="joint_storage:7.1(8)",
                    source=SOURCE,
                    page=23,
                    quote=JOINT_STORAGE_RISK_QUOTE,
                ),
                Citation(
                    doc_id=RULE_VERSION,
                    field="scope:table1:joint_storage",
                    source=SOURCE,
                    page=3,
                    quote="In the case of joint \nstorage, no. 7 > 200 kg",
                ),
            ],
        )

    return CheckCompatibilityOutput(
        verdict=Verdict.INSUFFICIENT_DATA,
        rule_source=SOURCE,
        note="Для заявленных условий нет проверенного правила. Требуется ручная оценка.",
    )
