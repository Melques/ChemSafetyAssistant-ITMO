"""TRGS 510 storage compatibility checker.

Uses the pinned historical TRGS 510 (January 2013, amended 19 November 2014)
as the authoritative reference. The compatibility CSV (301 class pairs) provides
the verdict for every combination of TRGS storage classes.

This edition is not the latest for practical application, but it remains a
solid, well-documented standard for educational purposes — the basis of this
project's curriculum on chemical storage safety.

Pinned scope exclusion §1(4)3 and a narrow application of §7.1(8) are still
enforced as additional constraints.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from chemsafety.config import ROOT
from chemsafety.corpus import sha256
from chemsafety.schemas import Citation, Verdict
from chemsafety.tools import ToolError

# ---------------------------------------------------------------------------
# Pinned TRGS 510 reference
# ---------------------------------------------------------------------------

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

# ---------------------------------------------------------------------------
# Compatibility CSV (301 class pairs)
# ---------------------------------------------------------------------------

_COMPAT_CSV_PATH: Path | None = None
_compat_table: dict[tuple[str, str], tuple[str, str, str]] | None = None


def _load_compat_table() -> dict[tuple[str, str], tuple[str, str, str]] | None:
    """Load the compatibility CSV into a lookup dict.

    Returns {(class_a, class_b): (verdict, source, note)} for every pair.
    """
    global _compat_table
    if _compat_table is not None:
        return _compat_table

    csv_path = _COMPAT_CSV_PATH or (ROOT / "data" / "reference" / "trgs510_compatibility.csv")
    if not csv_path.is_file():
        return None

    try:
        table: dict[tuple[str, str], tuple[str, str, str]] = {}
        with csv_path.open(encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                a, b = row["class_a"].strip(), row["class_b"].strip()
                verdict = row["verdict"].strip().lower()
                source = row.get("source", "").strip()
                note = row.get("note", "").strip()
                table[(a, b)] = (verdict, source, note)
                # Also store reverse pair
                table[(b, a)] = (verdict, source, note)
        _compat_table = table
        return table
    except Exception:
        return None


def _verdict_from_csv(verdict_str: str) -> Verdict | None:
    """Map CSV verdict string to Verdict enum."""
    mapping = {
        "allowed": Verdict.ALLOWED,
        "restricted": Verdict.RESTRICTED,
        "separate": Verdict.SEPARATE,
    }
    return mapping.get(verdict_str.strip().lower())


# ---------------------------------------------------------------------------
# UN hazard class → TRGS storage class mapping
# ---------------------------------------------------------------------------

# Maps UN hazard class keywords (as they appear in substances.csv) to TRGS
# storage classes. When a UN class maps to multiple TRGS classes, the most
# common/default is chosen; flash-point refinement can be added later.
_UN_TO_TRGS: dict[str, str] = {
    # Class 1: Explosives
    "1": "1",
    # Class 2: Gases
    "2.1": "2A",  # Flammable gases
    "2.2": "2B",  # Non-flammable, non-toxic gases
    "2.3": "6.1A",  # Toxic gases
    # Class 3: Flammable liquids (default; flash point refinement possible)
    "3": "3",
    # Class 4: Flammable solids
    "4.1": "4.1A",  # Flammable solids (default)
    "4.2": "4.2",  # Spontaneously flammable
    "4.3": "4.3",  # Water-reactive
    # Class 5: Oxidizers and organic peroxides
    "5.1": "5.1A",  # Oxidizing substances (default)
    "5.2": "5.2",  # Organic peroxides
    # Class 6: Toxic and infectious
    "6.1": "6.1A",  # Toxic (default)
    "6.2": "6.2",  # Infectious
    # Class 8: Corrosive
    "8": "8A",  # Corrosive (default)
    # Class 9: Miscellaneous
    "9": "10",  # Miscellaneous → TRGS 10
}


def derive_trgs_class(un_class: str | None) -> str | None:
    """Derive a TRGS storage class from a UN hazard class string.

    The un_class parameter is the raw value from substances.csv, e.g.
    "Класс опасности по ООН: 3; Группа упаковки по ООН: II" or "3".

    Returns the TRGS storage class string or None if not mappable.
    """
    if not un_class:
        return None

    # Extract the UN class number (e.g. "3", "2.1", "6.1")
    match = re.search(r"(?:ООН[:\s]*)?(\d+(?:\.\d+)?)", un_class)
    if not match:
        return None

    un_num = match.group(1)
    return _UN_TO_TRGS.get(un_num)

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
    compat_table: dict[tuple[str, str], tuple[str, str, str]] | None = None,
) -> CheckCompatibilityOutput | ToolError:
    """Check storage compatibility using TRGS 510 class pairs.

    loose_bulk means stored loose in bulk, NOT sacks, big bags or IBCs.
    User-supplied class sources are declarations, not automatically verified SDS.

    The compatibility CSV (301 pairs) is the primary verdict source.
    Pinned scope exclusion (§1(4)3) and risk rule (§7.1(8)) are additional constraints.
    """
    table = compat_table or _load_compat_table()

    for value in (inp.storage_class_a, inp.storage_class_b):
        if value is not None and value not in VALID_CLASSES:
            return ToolError(code="invalid_input", message=f"Unsupported storage class: {value}")

    # --- loose_bulk scope exclusion (always first) ---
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

    # --- Validate required inputs ---
    missing = [
        key
        for key in ("storage_class_a", "storage_class_b", "class_source_a", "class_source_b")
        if not getattr(inp, key) or not str(getattr(inp, key)).strip()
    ]
    if inp.storage_mode == "unknown":
        missing.append("storage_mode")

    # If classes are missing, return INSUFFICIENT_DATA with list of missing fields
    if missing:
        return CheckCompatibilityOutput(
            verdict=Verdict.INSUFFICIENT_DATA,
            rule_source=SOURCE,
            missing_inputs=missing,
            note=(
                "Нужны подтверждённые классы хранения обоих веществ, их источники и способ хранения. "
                if "storage_class" in " ".join(missing)
                else ""
            ),
        )

    # --- CSV lookup: primary verdict source ---
    class_a = inp.storage_class_a.strip()
    class_b = inp.storage_class_b.strip()
    pair_key = (class_a, class_b)

    csv_verdict = None
    csv_note = ""
    if table and pair_key in table:
        verdict_str, source_note, nr_note = table[pair_key]
        csv_verdict = _verdict_from_csv(verdict_str)
        if csv_verdict is None:
            csv_verdict = Verdict.INSUFFICIENT_DATA

        # Build note with CSV info
        parts = [f"Совместное хранение по TRGS 510: {verdict_str}."]
        if source_note:
            parts.append(f"Источник: {source_note}.")
        if nr_note:
            parts.append(f"Правило: {nr_note}.")
        csv_note = " ".join(parts)

    # --- §7.1(8) substantial risk increase rule ---
    # This rule overrides CSV verdicts: if risk is confirmed and conditions
    # are met, storage is ALWAYS separate regardless of CSV.
    if inp.substantial_risk_increase_confirmed:
        if not inp.risk_assessment_source or not inp.risk_assessment_source.strip():
            missing.append("risk_assessment_source")
        if len(set(inp.assessment_doc_ids)) != 2:
            missing.append("assessment_doc_ids")
        if inp.total_quantity_kg is None:
            missing.append("total_quantity_kg")
        if not inp.warehouse_scope_confirmed:
            missing.append("warehouse_scope_confirmed")

        if (
            not missing
            and inp.storage_mode == "non_stationary_containers"
            and {class_a, class_b} <= {"3", "5.1B"}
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

    # Default: return CSV verdict if available, otherwise INSUFFICIENT_DATA
    if csv_verdict is not None:
        return CheckCompatibilityOutput(
            verdict=csv_verdict,
            rule_source=SOURCE,
            note=csv_note,
            citations=[
                Citation(
                    doc_id=RULE_VERSION,
                    field=f"compat:{class_a}:{class_b}",
                    source="data/reference/trgs510_compatibility.csv",
                    page=None,
                    quote=f"{class_a} ↔ {class_b}: {csv_note}",
                )
            ],
        )

    return CheckCompatibilityOutput(
        verdict=Verdict.INSUFFICIENT_DATA,
        rule_source=SOURCE,
        missing_inputs=missing,
        note=(
            "Для указанной пары классов хранения нет правила в таблице совместимости TRGS 510. "
            "Требуется ручная проверка по полному тексту норматива."
            if table and pair_key not in table
            else "Недостаточно данных для вынесения вердикта."
            if missing
            else "Для указанных условий нет применимого проверенного правила."
        ),
    )
