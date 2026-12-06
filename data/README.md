# Data

## Main substances table

`processed/substances.csv` — result of parsing local HTML cards from `raw/sds/ILO/`.
Current corpus: 1691 cards, 50 columns. One row corresponds to one document.
The old Carl Roth products table has been replaced by this export; its 19 PDFs were deleted.

Run from the project root:

```powershell
python scripts/parse_ilo_cards.py
python scripts/view_ilo_cards.py
```

The first command generates a single CSV `data/processed/substances.csv`. The second updates
the local HTML viewer `data/processed/ilo_cards.html` with search, sorting,
and full cards. Refresh the browser page after rebuilding.

CSV headers are in English; text is preserved in the source language (currently `ru` in this corpus).
No translation, chemical fact supplementation, or unit recalculation is performed.
Missing values are empty. Format — UTF-8 with BOM, delimiter — comma;
line breaks within cells are CSV-quoted.

All 50 columns and their order are defined in `FIELDNAMES` of `scripts/parse_ilo_cards.py`.
They include identifiers, hazards, prevention, first aid, storage,
classification, physical-chemical properties, exposure, ecology, and notes.

- `source` — path to the source HTML relative to `data/raw/sds/ILO/`.
- `lang` — card language; the HTML wrapper language is not used instead of content language.
- `doc_id` — `ilo_icsc_<number>_<lang>[_v<version>]`.
- `vapour_pressure` and `solubility_in_water` retain the complete property line,
  including real units and measurement temperature.
- `transportation` contains the transport block, `un_classification` — its UN subsection.

On card structure error or duplicate `doc_id`, the export fails with an error,
without replacing the previous CSV. For parser verification:

```powershell
python -m pytest tests/test_parse_ilo_cards.py
```

## Other files

| Path | Purpose |
|---|---|
| `raw/sds/ILO/` | Source ILO/ICSC HTML cards |
| `raw/trgs_510.pdf`, `raw/TRGS-510_EN_2014-11.pdf` | TRGS 510 documents for storage rules |
| `reference/trgs510_compatibility.csv` | Joint storage table (301 TRGS class pairs) |
| `substance_candidates.csv`, `substances_catalog.xlsx` | Previous plan and catalog; do not reflect the current ILO table |
| `reference/pubchem_identity_snapshot.json` | Previously saved PubChem responses for the candidate list |

Old fields `selected_sds_count` in the candidate list and the SDS registry in Excel belong
to the previous corpus, whose PDFs were deleted. For current data, use `processed/substances.csv`.
TRGS 510 documents are preserved; the compatibility table is based on the pinned edition
TRGS 510 (2013/2014) and is used as a standard for educational purposes.
`scripts/build_index.py` generates chunks by ICSC fields and a manifest with source SHA-256.
The working pipeline uses the current CSV and verifies the presence of its values in source HTML.
PDF download stubs and external corpora are not connected to this pipeline.

Source cards were obtained from ILO/ICSC; the loader is located in
`src/chemsafety/parsing/fetch_icsc_cards.py`. Rights to source materials are determined by
their copyright holders; the project license does not replace source conditions.
