"""Export the deterministic LGK audit for every ICSC card."""

import csv
from collections import Counter
from pathlib import Path

from chemsafety.config import ROOT, load_settings
from chemsafety.corpus import Corpus
from chemsafety.tools.storage_classes import audit_storage_classes

REPORT = ROOT / "reports/storage-class-audit.csv"


def main(output: Path = REPORT) -> None:
    settings = load_settings()
    corpus = Corpus.load(settings.paths["substances"], settings.paths["raw_sds"] / "ILO")
    decisions = audit_storage_classes(corpus, list(corpus.records))
    if all(decision.reason == "rule_source_unavailable" for decision in decisions.values()):
        raise RuntimeError("Cannot audit storage classes without the pinned TRGS 510 PDF")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "icsc_number", "cas", "substance", "lgk", "result", "icsc_source", "un_classification",
            "card_evidence_field", "card_evidence", "trgs_source", "trgs_pdf_page", "trgs_evidence",
        ])
        for doc_id, decision in sorted(decisions.items()):
            row = corpus.records[doc_id]
            match = decision.match
            rule = match.citations[-1] if match else None
            card_evidence = match.citations[1] if match and len(match.citations) > 2 else None
            writer.writerow([
                row["icsc_number"], row["cas"], row["name"], match.storage_class if match else "",
                decision.reason, row["source"], row["un_classification"],
                card_evidence.field if card_evidence else "", card_evidence.quote if card_evidence else "",
                rule.source if rule else "", rule.page if rule else "", rule.quote if rule else "",
            ])
    counts = Counter(decision.reason for decision in decisions.values())
    print(f"{len(decisions)} cards checked, {counts['assigned']} classes assigned")
    for reason, count in counts.most_common():
        print(f"{reason}: {count}")
    print(output)


if __name__ == "__main__":
    main()
