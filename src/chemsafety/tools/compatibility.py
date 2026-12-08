"""Conservative evaluation of the reviewed historical TRGS 510 rules."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from chemsafety.config import ROOT
from chemsafety.corpus import sha256
from chemsafety.schemas import Citation, Verdict
from chemsafety.tools import ToolError

_COMPATIBILITY_TABLE: dict[tuple[str, str], str] | None = None
_COMPATIBILITY_TABLE_PATH = ROOT / "data" / "reference" / "trgs510_compatibility.csv"


def _load_compatibility_table() -> dict[tuple[str, str], str]:
    """Load the pairwise TRGS 510 compatibility table from CSV."""
    global _COMPATIBILITY_TABLE
    if _COMPATIBILITY_TABLE is not None:
        return _COMPATIBILITY_TABLE
    table: dict[tuple[str, str], str] = {}
    with _COMPATIBILITY_TABLE_PATH.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        for row in reader:
            a = row["class_a"].strip()
            b = row["class_b"].strip()
            verdict = row["verdict"].strip()
            table[(a, b)] = verdict
            table[(b, a)] = verdict
    _COMPATIBILITY_TABLE = table
    return table


def _find_most_restrictive(verdicts: list[str]) -> str:
    """Return the most restrictive verdict from a list of pairwise verdicts."""
    priority = [
        Verdict.INSUFFICIENT_DATA,
        Verdict.RESTRICTED,
        Verdict.SEPARATE,
        Verdict.ALLOWED,
    ]
    for v in priority:
        if any(ver == v.value for ver in verdicts):
            return v.value
    return Verdict.ALLOWED.value


# Mapping of abbreviated classes to their full TRGS 510 equivalents.
# E.g. "6.1" → ["6.1A", "6.1B", "6.1C", "6.1D"].
# "2.2" (UN class for non-flammable non-toxic gases) maps to 2A/2B.
CLASS_EXPANSIONS: dict[str, list[str]] = {
    "6.1": ["6.1A", "6.1B", "6.1C", "6.1D"],
    "2.2": ["2A", "2B"],
    "2": ["2A", "2B"],
    "4.1": ["4.1A", "4.1B"],
    "5.1": ["5.1A", "5.1B", "5.1C"],
    "8": ["8A", "8B"],
}


def _expand_class(cls: str) -> list[str]:
    """Return the list of full TRGS classes that ``cls`` may refer to."""
    return CLASS_EXPANSIONS.get(cls, [cls])


def _lookup_pair(table: dict[tuple[str, str], str], a: str, b: str) -> str | None:
    """Look up a pair in the compatibility table, expanding abbreviated classes.

    Returns the verdict string or ``None`` when the pair is not present.
    When a class expands to multiple values (e.g. "2.2" → ["2A", "2B"]),
    returns the most restrictive verdict among all matched pairs.
    """
    expanded_a = _expand_class(a)
    expanded_b = _expand_class(b)
    verdicts: list[str] = []
    for ca in expanded_a:
        for cb in expanded_b:
            verdict = table.get((ca, cb))
            if verdict is not None:
                verdicts.append(verdict)
    if verdicts:
        # Return the most restrictive verdict.
        priority = [
            Verdict.INSUFFICIENT_DATA,
            Verdict.RESTRICTED,
            Verdict.SEPARATE,
            Verdict.ALLOWED,
        ]
        for v in priority:
            if v.value in verdicts:
                return v.value
    return None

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
        return CheckCompatibilityOutput(
            verdict=Verdict.INSUFFICIENT_DATA,
            rule_source=SOURCE,
            missing_inputs=missing,
            note="Укажите условия совместного хранения и источники входных данных: " + ", ".join(missing),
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
        note="Для заявленных условий нет проверенного правила. Требуется ручная оценка.",
    )


def lookup_compatibility(class_a: str, class_b: str) -> str | None:
    """Look up a single pair verdict in the loaded compatibility table.

    Returns the verdict string or ``None`` when the pair is not present.
    """
    table = _load_compatibility_table()
    return table.get((class_a, class_b))


def check_multi_substance_compatibility(
    storage_classes: list[str],
    substance_names: list[str] | None = None,
) -> CheckCompatibilityOutput:
    """Evaluate pairwise TRGS 510 compatibility for *n* substances.

    Parameters
    ----------
    storage_classes:
        UN storage class for each substance (e.g. ``["3", "5.1B", "6.1"]``).
    substance_names:
        Optional human-readable names for the answer text.
    """
    if substance_names is None:
        substance_names = [f"вещество {i+1}" for i in range(len(storage_classes))]

    if len(storage_classes) < 2:
        return CheckCompatibilityOutput(
            verdict=Verdict.INSUFFICIENT_DATA,
            rule_source="data/reference/trgs510_compatibility.csv",
            note="Для оценки совместимости нужно минимум 2 вещества.",
        )

    missing = [
        name for name, cls in zip(substance_names, storage_classes) if not cls or not cls.strip()
    ]
    if missing:
        return CheckCompatibilityOutput(
            verdict=Verdict.INSUFFICIENT_DATA,
            rule_source="data/reference/trgs510_compatibility.csv",
            note="У веществ нет класса хранения: " + ", ".join(missing),
        )

    table = _load_compatibility_table()
    pairwise: list[tuple[str, str, str, str, str]] = []
    verdicts: list[str] = []

    for i in range(len(storage_classes)):
        for j in range(i + 1, len(storage_classes)):
            a, b = storage_classes[i], storage_classes[j]
            name_a, name_b = substance_names[i], substance_names[j]
            verdict = _lookup_pair(table, a, b)
            if verdict is None:
                verdict = Verdict.INSUFFICIENT_DATA.value
            pairwise.append((name_a, a, name_b, b, verdict))
            verdicts.append(verdict)
            print(f"  - {name_a} ({a}) ↔ {name_b} ({b}): {verdict}")

    overall = _find_most_restrictive(verdicts)

    if overall == Verdict.ALLOWED.value:
        answer_text = (
            f"Совместное хранение всех {len(storage_classes)} веществ разрешено "
            f"по TRGS 510 (таблица совместимости)."
        )
    elif overall == Verdict.RESTRICTED.value:
        answer_text = (
            f"Совместное хранение всех {len(storage_classes)} веществ ограничено "
            f"по TRGS 510. Следуйте условиям хранения для пар с вердиктом restricted."
        )
    elif overall == Verdict.SEPARATE.value:
        answer_text = (
            f"Совместное хранение всех {len(storage_classes)} веществ в одном помещении "
            f"не допускается по TRGS 510. "
            f"Некоторые пары требуют раздельного хранения."
        )
    else:
        answer_text = (
            f"Для некоторых пар из {len(storage_classes)} веществ недостаточно данных "
            f"для определения совместимости по TRGS 510."
        )

    details = "\n".join(f"  - {na} ({ca}) ↔ {nb} ({cb}): {v}" for na, ca, nb, cb, v in pairwise)
    note = answer_text + "\nДетали попарной совместимости:\n" + details

    return CheckCompatibilityOutput(
        verdict=Verdict(overall),
        rule_source="data/reference/trgs510_compatibility.csv",
        note=note,
    )
