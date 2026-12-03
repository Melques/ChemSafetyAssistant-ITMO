"""Conservative document selection from explicit IDs, CAS and source names."""

import re
from dataclasses import dataclass, field

from chemsafety.corpus import Corpus
from chemsafety.retrieval.bm25 import tokenize


@dataclass
class Resolution:
    doc_ids: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    reason: str = ""


class Resolver:
    def __init__(self, corpus: Corpus):
        self.corpus = corpus
        self.names = {}
        for doc_id, row in corpus.records.items():
            # Parenthetical qualifiers are deliberately NOT used to auto-select
            # one concentration/form. All matching forms remain candidates.
            core = re.sub(r"\([^)]*\)", "", row["name"])
            self.names[doc_id] = set(tokenize(core))

    def resolve(self, question: str, selected: list[str] | None = None) -> Resolution:
        records = self.corpus.records
        cas_numbers = list(dict.fromkeys(re.findall(r"\b\d{2,7}-\d{2}-\d\b", question)))
        if selected:
            selected = list(dict.fromkeys(selected))
            if len(selected) > 2 or any(d not in records for d in selected):
                return Resolution(reason="Выберите одну или две существующие карточки ICSC.")
            if any(not any(records[d]["cas"] == c for d in selected) for c in cas_numbers):
                return Resolution(reason="CAS в вопросе не совпадает с выбранными карточками.")
            tokens = set(tokenize(question))
            named = {d: name for d, name in self.names.items() if name and name <= tokens}
            named = {d: n for d, n in named.items() if not any(n < other for other in named.values())}
            if any(not any(self.names[d] == n for d in selected) for n in named.values()):
                return Resolution(reason="Название вещества в вопросе не совпадает с выбранными карточками.")
            return Resolution(doc_ids=selected)
        if cas_numbers:
            groups = [[d for d, r in records.items() if r["cas"] == cas] for cas in cas_numbers]
            if any(not group for group in groups):
                return Resolution(reason="Для одного из указанных CAS карточка не найдена. Уточните CAS.")
            candidates = [d for group in groups for d in group]
            if any(len(group) != 1 for group in groups):
                return Resolution(
                    candidates=candidates,
                    reason="CAS соответствует нескольким карточкам. "
                    "Выберите конкретную форму вещества и документ.",
                )
            if len(candidates) > 2:
                return Resolution(reason="Разбейте вопрос на запросы не более чем о двух веществах.")
            return Resolution(doc_ids=candidates)
        icscs = re.findall(r"\bICSC\s*[:#]?\s*(\d{4})\b", question, flags=re.I)
        if icscs:
            groups = [[d for d, r in records.items() if r["icsc_number"] == i] for i in icscs]
            candidates = [d for g in groups for d in g]
            if any(len(g) != 1 for g in groups) or len(candidates) > 2:
                return Resolution(candidates=candidates, reason="Уточните одну или две карточки ICSC.")
            return Resolution(doc_ids=candidates)
        tokens = set(tokenize(question))
        matches = {d: name for d, name in self.names.items() if name and name <= tokens}
        # E.g. do not select hydrogen when the full matched name is hydrogen peroxide.
        matches = {d: n for d, n in matches.items() if not any(n < other for other in matches.values())}
        if not matches:
            return Resolution(
                reason="Не удалось однозначно определить вещество. "
                "Укажите CAS, номер ICSC или выберите карточку."
            )
        ids = sorted(matches)
        if len(ids) > 2 or len({tuple(sorted(v)) for v in matches.values()}) != len(ids):
            return Resolution(
                candidates=ids,
                reason="Название соответствует нескольким формам вещества. "
                "Выберите карточку с нужной формой и концентрацией.",
            )
        # Do not resolve a generic substance card as a supplier/concentration SDS.
        if re.search(r"\d\s*%", question) and not all("%" in records[d]["name"] for d in ids):
            return Resolution(
                candidates=ids,
                reason="Концентрация из вопроса не подтверждена названием "
                "карточки. Нужен документ для указанного продукта/концентрации.",
            )
        return Resolution(doc_ids=ids)


def is_compatibility_question(question: str) -> bool:
    return bool(
        re.search(
            r"совмест|вместе|рядом|одн\w*\s+(?:шкаф|склад|помещен)|смеш|реакци.*между|compatib|together|mix|"
            r"(?:хран|store).{0,180}(?:\sс\s|\swith\s)",
            question,
            re.I,
        )
    )


def requested_fields(question: str) -> set[str] | None:
    """Route common intents to real CSV fields; no invented SDS section numbers."""
    q = question.lower()
    if is_compatibility_question(q):
        return {"storage", "chemical_dangers", "specific_hazards"}
    patterns = [
        (r"кипен|кипит|boil", {"boiling_point"}),
        (r"плавл|melting", {"melting_point"}),
        (r"вспыш|flash point", {"flash_point"}),
        (r"самовоспламен|auto.?ignition", {"auto_ignition_temperature"}),
        (r"растворим|solub", {"solubility_in_water"}),
        (r"давлен.*пар|vapou?r pressure", {"vapour_pressure"}),
        (r"формул|formula", {"formula"}),
        (r"молекуляр.*масс|molecular", {"molecular_mass"}),
        (
            r"перв.*помощ|first aid|попал.*глаз",
            {f"{r}_first_aid" for r in ("inhalation", "skin_contact", "eye_contact", "ingestion")},
        ),
        (
            r"сиз|перчат|защит|респиратор|ppe|protect|glove",
            {f"{r}_prevention" for r in ("inhalation", "skin_contact", "eye_contact", "ingestion")},
        ),
        (r"хран|storage|store", {"storage", "packaging", "chemical_dangers"}),
        (r"туш|пожар|fire", {"fire_fighting", "specific_hazards", "preventive_measures"}),
        (r"разлив|утеч|spill", {"spillage_disposal"}),
        (
            r"классификац|маркиров|classification|labell|ghs|сгс|h.код",
            {"classification_and_labelling", "eu_classification"},
        ),
    ]
    fields = set()
    for pattern, targets in patterns:
        if re.search(pattern, q):
            fields.update(targets)
    return fields or None
