"""Conservative, read-only TRGS scope check. Unreviewed pair CSV is NOT executable rules.

Pinned historical TRGS 2013/2014: scope exclusion §1(4)3 and a narrow application
of §7.1(8) to already assessed substantial risk. No permission rules are enabled.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from chemsafety.config import ROOT
from chemsafety.corpus import sha256
from chemsafety.schemas import Citation, Verdict
from chemsafety.tools import ToolError

RULE_VERSION = "TRGS-510-2013-amended-2014-11-19:reviewed-v1"
SOURCE = "data/raw/TRGS-510_EN_2014-11.pdf"
SOURCE_HASH = "fb579a16f19c46a68d5549723e22e30ef514c38496e2dee73ede9ce0e4ff0bb4"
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


def check_compatibility(
    inp: CheckCompatibilityInput,
    *,
    source_path: Path | None = None,
) -> CheckCompatibilityOutput | ToolError:
    """Require sourced classes; never turn unknown/conditions into permission.

    loose_bulk means stored loose in bulk, NOT sacks, big bags or IBCs.
    User-supplied class sources are declarations, not automatically verified SDS.
    """
    for value in (inp.storage_class_a, inp.storage_class_b):
        if value is not None and value not in VALID_CLASSES:
            return ToolError(code="invalid_input", message=f"Unsupported storage class: {value}")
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
    if inp.substantial_risk_increase_confirmed:
        if not inp.risk_assessment_source or not inp.risk_assessment_source.strip():
            missing.append("risk_assessment_source")
        if len(set(inp.assessment_doc_ids)) != 2:
            missing.append("assessment_doc_ids")
        if inp.total_quantity_kg is None:
            missing.append("total_quantity_kg")
        if not inp.warehouse_scope_confirmed:
            missing.append("warehouse_scope_confirmed")
        # Deliberately narrow demonstration scope; do not extend to other classes,
        # amounts or special storage arrangements without reviewing their rules.
        if (
            not missing
            and inp.storage_mode == "non_stationary_containers"
            and {inp.storage_class_a, inp.storage_class_b} <= {"3", "5.1B"}
            and inp.total_quantity_kg > 200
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
                        quote=(
                            "must also not \nbe stored jointly if this can cause "
                            "a substantial increase in risk."
                        ),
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
        missing_inputs=missing,
        note=(
            "Нужны подтверждённые классы хранения обоих веществ, их источники и способ хранения. "
            if missing
            else ""
        )
        + "Для указанных условий нет применимого проверенного правила. Строки исходного CSV TRGS "
        "с нераскрытыми условиями не используются как разрешение или запрет.",
    )
