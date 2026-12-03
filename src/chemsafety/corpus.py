"""Local ICSC corpus. No enrichment, chemical inference or network requests."""

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from chemsafety.schemas import CAS_PATTERN, Chunk, DocumentChoice

FIELD_LABELS = {
    "specific_hazards": "особые опасности пожар взрыв",
    "preventive_measures": "профилактика пожара меры предосторожности",
    "fire_fighting": "тушение пожара",
    "spillage_disposal": "ликвидация утечки разлив",
    "storage": "хранение хранить склад",
    "packaging": "упаковка тара",
    "classification_and_labelling": "классификация маркировка GHS СГС опасность",
    "transportation": "транспортировка",
    "un_classification": "классификация ООН",
    "physical_state_and_appearance": "агрегатное состояние внешний вид запах цвет",
    "physical_dangers": "физические опасности",
    "chemical_dangers": "химические опасности реакции несовместимость",
    "formula": "химическая формула",
    "molecular_mass": "молекулярная масса",
    "boiling_point": "температура кипения кипит",
    "melting_point": "температура плавления плавится",
    "relative_vapour_density_air_1": "относительная плотность паров",
    "flash_point": "температура вспышки",
    "auto_ignition_temperature": "температура самовоспламенения",
    "explosive_limits_vol_percent_in_air": "пределы взрываемости",
    "vapour_pressure": "давление пара",
    "solubility_in_water": "растворимость в воде",
    "routes_of_exposure": "пути воздействия",
    "effects_of_short_term_exposure": "кратковременное воздействие",
    "inhalation_risk": "риск вдыхания",
    "effects_of_long_term_or_repeated_exposure": "длительное повторное воздействие",
    "occupational_exposure_limits": "предельно допустимая концентрация ПДК",
    "environment": "окружающая среда экология",
    "notes": "примечания",
    "eu_classification": "классификация ЕС",
}
for _route, _label in {
    "inhalation": "вдыхание дыхание",
    "skin_contact": "кожа руки",
    "eye_contact": "глаза",
    "ingestion": "проглатывание",
}.items():
    for _suffix, _action in {
        "symptoms": "симптомы",
        "prevention": "профилактика защита СИЗ",
        "first_aid": "первая помощь",
    }.items():
        FIELD_LABELS[f"{_route}_{_suffix}"] = f"{_label} {_action}"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SourceText(HTMLParser):
    """Independent text-presence check, including the pictogram alt text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.parts.append(dict(attrs).get("alt") or "")


def contained_file(directory: Path, relative: str) -> Path:
    path = (directory / relative).resolve()
    if not path.is_relative_to(directory.resolve()) or not path.is_file():
        raise ValueError(f"Missing or unsafe source path: {relative}. Run scripts/parse_ilo_cards.py.")
    return path


def split_text(text: str, max_chars: int):
    """Return exact substrings; preserve numbers, units and qualifiers."""
    while len(text) > max_chars:
        cut = max(text.rfind("\n", 0, max_chars), text.rfind(". ", 0, max_chars))
        cut = cut + 1 if cut > max_chars // 2 else max_chars
        yield text[:cut]
        text = text[cut:]
    if text:
        yield text


@dataclass
class Corpus:
    records: dict[str, dict[str, str]]
    chunks: list[Chunk]
    csv_sha256: str
    source_hashes: dict[str, str]

    @classmethod
    def load(cls, csv_path: Path, raw_dir: Path, max_chars: int = 1500) -> "Corpus":
        if max_chars < 200:
            raise ValueError("chunk_max_chars must be >= 200")
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            required = {"name", "doc_id", "icsc_number", "cas", "lang", "source", *FIELD_LABELS}
            if not required <= set(reader.fieldnames or []):
                raise ValueError("Expected the parsed ICSC CSV, not a supplier SDS registry")
            rows = list(reader)
        records, chunks, source_hashes = {}, [], {}
        for row in rows:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("Malformed CSV row")
            doc_id = row["doc_id"]
            if not doc_id or doc_id in records:
                raise ValueError(f"Missing or duplicate doc_id: {doc_id}")
            path = contained_file(raw_dir, row["source"])
            source = "data/raw/sds/ILO/" + path.relative_to(raw_dir.resolve()).as_posix()
            digest = sha256(path)
            source_text = SourceText()
            source_text.feed(path.read_text(encoding="utf-8-sig"))
            normalized = "".join("".join(source_text.parts).split())
            source_hashes[source] = digest
            records[doc_id] = {**row, "source": source}
            cas = row["cas"] if re.fullmatch(CAS_PATTERN, row["cas"]) else None
            for field in FIELD_LABELS:
                if not row[field].strip():
                    continue
                for line in row[field].splitlines():
                    if "".join(line.split()) not in normalized:
                        raise ValueError(
                            f"CSV/source mismatch: {doc_id}/{field}. Run scripts/parse_ilo_cards.py."
                        )
                for i, text in enumerate(split_text(row[field], max_chars)):
                    chunks.append(
                        Chunk(
                            chunk_id=f"{doc_id}:{field}:{i}",
                            doc_id=doc_id,
                            vendor="ILO/WHO",
                            substance=row["name"],
                            cas=cas,
                            lang=row["lang"],
                            field=field,
                            source=source,
                            source_sha256=digest,
                            text=text,
                        )
                    )
        if not records:
            raise ValueError("ICSC corpus is empty")
        return cls(records, chunks, sha256(csv_path), source_hashes)

    def choice(self, doc_id: str) -> DocumentChoice:
        row = self.records[doc_id]
        return DocumentChoice(**{key: row[key] for key in DocumentChoice.model_fields})

    def write_index(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as stream:
                for chunk in self.chunks:
                    stream.write(chunk.model_dump_json() + "\n")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        path.with_suffix(".manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "csv_sha256": self.csv_sha256,
                    "documents": len(self.records),
                    "chunks": len(self.chunks),
                    "source_sha256": self.source_hashes,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
