"""Conservative application of selected branches of the pinned TRGS 510 Annex 4."""

import re
from dataclasses import dataclass

from pydantic import BaseModel

from chemsafety.config import ROOT
from chemsafety.corpus import Corpus, sha256
from chemsafety.schemas import Citation
from chemsafety.tools.compatibility import FLAMMABLE_LIQUID_LABEL, RULE_VERSION, SOURCE, SOURCE_HASH

_UN_CODE = r"(?:1(?:\.[1-6][A-Z]?)?|2(?:\.[1-3])?|3|4\.[1-3]|5\.[12]|6\.[12]|7|8|9)"
_TRANSPORT = re.compile(
    rf"Класс опасности по ООН: (?P<primary>{_UN_CODE})"
    rf"(?:; Дополнительные риски по ООН: (?P<subsidiary>{_UN_CODE}(?: (?:and|и) {_UN_CODE})*))?"
    r"(?:; Группа упаковки по ООН: (?P<group>I{1,3}))?"
)
_SPECIAL_UN_NUMBERS = {"1051", "1052", "1057", "1942", "1950", "2067", "2071", "3375"}
_EU_RISK_PHRASES = re.compile(r"(?:^|;\s*)R:\s*(\d+(?:[-/]\d+)*)(?=\s*(?:;|$))")
_HIGHER_EU_RISKS = {"1", "2", "3", "4", "5", "6", "7", "8", "9", "15", "16", "17"}
_EXPLOSIVE = (
    "Взрывчатое вещество; опасность взрыва массой",
    "Неустойчивое взрывчатое вещество",
)
_GAS = (
    "Содержит газ под давлением; при нагревании может взорваться",
    "Чрезвычайно легковоспламеняющийся газ",
    "Легковоспламеняющийся газ",
)
_STRONG_OXIDIZER = "Может вызвать пожар или взрыв; сильный окислитель"
_OXIDIZER = ("Может усилить возгорание; окислитель", "Может вызвать или усилить возгорание; окислитель")


@dataclass(frozen=True)
class Branch:
    transport: str
    lgk: str
    page: int
    quote: str
    labels: tuple[str, ...] = ()
    packing_groups: tuple[str, ...] = ()


# Precedence follows the flowchart; it is independent of the primary/subsidiary order.
_BRANCHES = (
    Branch("1", "1", 48, "Explosive? Yes Storage class 1", _EXPLOSIVE),
    Branch("6.2", "6.2", 48, "Infectious? Stor. class 6.2"),
    Branch("7", "7", 48, "Radioactive? Yes Storage class 7"),
    Branch("2", "2A", 48, "Gas? Stor. class 2 A", _GAS),
    Branch("5.2", "5.2", 49, "Organic peroxide or self-reactive? Stor. class 5.2",
           ("При нагревании может вызвать пожар",)),
    Branch("4.2", "4.2", 49, "Pyrophoric or self-heating? Yes Stor. class 4.2", (
        "Спонтанно воспламеняется при соприкосновении с воздухом",
        "Опасность самонагревания; возможность возгорания",
        "В больших количествах происходит самонагревание; возможность возгорания",
    )),
    Branch("4.3", "4.3", 49, "Stor. class 4.3", (
        "При соприкосновении с водой выделяет легковоспламеняющиеся газы, способные к самовозгоранию",
        "При соприкосновении с водой выделяет воспламеняющиеся газы, способные к самовозгоранию",
    )),
    Branch("4.1", "4.1B", 49, "Stor. class 4.1 B", ("Воспламеняющееся твердое вещество",)),
    Branch("5.1", "5.1A", 50, "Strongly oxidising? Stor. class 5.1 A", (_STRONG_OXIDIZER,), ("I",)),
    Branch("5.1", "5.1B", 50, "Oxidising? Yes Stor. class 5.1 B", _OXIDIZER, ("II", "III")),
    Branch("3", "3", 50, "Flammable liquid? Storage class 3", (
        FLAMMABLE_LIQUID_LABEL, "Горючая жидкость и пар", "Чрезвычайно легковоспламеняющаяся жидклсть и пар",
        "Чрезвычайно легковоспламеняющаяся жидкость и пар",
    )),
)


class StorageClassMatch(BaseModel):
    storage_class: str
    source: str
    citations: list[Citation]


@dataclass(frozen=True)
class StorageClassDecision:
    reason: str
    match: StorageClassMatch | None = None


def _transport_class(code: str) -> str:
    return code.split(".")[0] if code.startswith(("1.", "2.")) else code


def _assigned(
    row: dict[str, str], lgk: str, page: int, rule_quote: str, fields: dict[str, str],
) -> StorageClassDecision:
    citations = [
        Citation(doc_id=row["doc_id"], field=field, source=row["source"], quote=quote)
        for field, quote in fields.items()
    ]
    citations.append(Citation(
        doc_id=RULE_VERSION, field=f"storage_class:annex4:{lgk}", source=SOURCE, page=page, quote=rule_quote,
    ))
    return StorageClassDecision("assigned", StorageClassMatch(
        storage_class=lgk,
        source=f"ICSC {row['icsc_number']} · TRGS 510 (2013/2014), прил. 4, стр. {page}",
        citations=citations,
    ))


def _classify(row: dict[str, str]) -> StorageClassDecision:
    number = row.get("un_number", "").strip()
    if number in _SPECIAL_UN_NUMBERS or (number and not re.fullmatch(r"[0-9]{4}", number)):
        return StorageClassDecision("un_number_requires_review")
    un_text = row["un_classification"]
    if not un_text.strip():
        return StorageClassDecision("transport_class_missing")
    transport = _TRANSPORT.fullmatch(un_text.strip())
    if not transport:
        return StorageClassDecision("transport_class_requires_review")

    primary = _transport_class(transport["primary"])
    hazards = {primary, *(
        _transport_class(code) for code in re.split(r" (?:and|и) ", transport["subsidiary"] or "") if code
    )}
    labels = {line.strip() for line in row["classification_and_labelling"].splitlines()}
    evidence = {"un_classification": un_text}

    # Ambiguous aerosol, explosive and oxidising evidence must not fall through to a lower class.
    if any(re.search(r"аэрозол|зажигал", text, re.I) for text in (*labels, row["name"])):
        return StorageClassDecision("higher_priority_hazard_requires_review")
    if "1" in hazards and (primary != "1" or not transport["primary"].startswith("1.")):
        return StorageClassDecision("higher_priority_hazard_requires_review")
    if ("expl" in labels or labels.intersection(_EXPLOSIVE)) and "1" not in hazards:
        return StorageClassDecision("higher_priority_hazard_requires_review")
    if "cylinder;gas" in labels and "2" not in hazards:
        return StorageClassDecision("classification_conflict")
    if "flam circle" in labels and hazards.isdisjoint({"2", "5.1"}):
        return StorageClassDecision("classification_conflict")

    for branch in _BRANCHES:
        label = next((label for label in branch.labels if label in labels), None)
        if branch.packing_groups and (
            primary != branch.transport or transport["group"] not in branch.packing_groups
        ):
            if label:
                return StorageClassDecision("classification_conflict")
            continue
        if branch.transport not in hazards:
            if label:
                return StorageClassDecision("higher_priority_hazard_requires_review")
            continue
        if branch.lgk == "2A" and not number:
            return StorageClassDecision("un_number_requires_review")
        if branch.lgk == "3":
            eu = _EU_RISK_PHRASES.search(row["eu_classification"])
            risks = set(re.split(r"[-/]", eu[1])) if eu else set()
            if risks.intersection(_HIGHER_EU_RISKS):
                return StorageClassDecision("higher_priority_hazard_requires_review")
            if not label and risks.intersection({"10", "11", "12"}):
                evidence["eu_classification"] = eu[0].lstrip("; ")
                return _assigned(row, branch.lgk, branch.page, branch.quote, evidence)
        if label:
            evidence["classification_and_labelling"] = label
        elif branch.lgk == "2A" and primary == "2" and re.search(
            r"\bгаз\b", row["physical_state_and_appearance"], re.I
        ):
            evidence["physical_state_and_appearance"] = row["physical_state_and_appearance"]
        elif branch.labels and branch.lgk != "1":
            return StorageClassDecision("classification_label_missing")
        return _assigned(row, branch.lgk, branch.page, branch.quote, evidence)

    if not hazards.isdisjoint({"6.1", "8"}):
        return StorageClassDecision("product_combustibility_requires_review")
    return StorageClassDecision("branch_requires_review")


def audit_storage_classes(corpus: Corpus, doc_ids: list[str]) -> dict[str, StorageClassDecision]:
    rule = ROOT / SOURCE
    if not rule.is_file() or sha256(rule) != SOURCE_HASH:
        return dict.fromkeys(doc_ids, StorageClassDecision("rule_source_unavailable"))
    return {doc_id: _classify(corpus.records[doc_id]) for doc_id in doc_ids}
