"""Rename ILO ICSC HTML files from icsc_number.html to name.html using substances.csv.

Run from the project root:
    python scripts/rename_ilo_files.py

Creates copies with new names in the same directory (originals are preserved).

Run with --in-place to actually rename (move) files instead of copying.
"""

from __future__ import annotations

import argparse
import csv
import re
import shutil
import sys
from collections import Counter
from pathlib import Path


def sanitize_filename(name: str) -> str:
    """Replace characters that are invalid or problematic in filenames."""
    bad = re.compile(r'[<>:"|?*/\\]')
    result = bad.sub("_", name)
    # Strip leading/trailing whitespace and dots
    result = result.strip(" .")
    # Collapse multiple underscores
    result = re.sub(r"_+", "_", result)
    return result


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    cli = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    cli.add_argument(
        "--csv", type=Path, default=root / "data/processed/substances.csv",
        help="path to substances.csv (default: data/processed/substances.csv)",
    )
    cli.add_argument(
        "--input", type=Path, default=root / "data/raw/sds/ILO",
        help="directory containing icsc_number.html files (default: data/raw/sds/ILO)",
    )
    cli.add_argument(
        "--in-place", action="store_true", dest="in_place",
        help="rename files in-place instead of copying",
    )
    args = cli.parse_args()

    csv_path = args.csv.resolve()
    input_dir = args.input.resolve()

    if not csv_path.is_file():
        print(f"ERROR: CSV not found: {csv_path}", file=sys.stderr)
        return 1
    if not input_dir.is_dir():
        print(f"ERROR: Input directory not found: {input_dir}", file=sys.stderr)
        return 1

    # Build mapping: icsc_number -> name
    mapping: dict[str, str] = {}
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        for row in reader:
            icsc = row.get("icsc_number", "").strip()
            name = row.get("name", "").strip()
            if icsc and name:
                mapping[icsc] = name

    if not mapping:
        print("ERROR: No icsc_number -> name mappings found in CSV", file=sys.stderr)
        return 1

    print(f"Loaded {len(mapping)} mappings from {csv_path}")

    # Find HTML files and process
    html_files = sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".html", ".htm"}
    )
    if not html_files:
        print(f"ERROR: No HTML files found in {input_dir}", file=sys.stderr)
        return 1

    stats = Counter()
    for html_file in html_files:
        stem = html_file.stem  # e.g. "0001"
        name = mapping.get(stem)
        if not name:
            stats["skipped_no_mapping"] += 1
            continue

        safe_name = sanitize_filename(name)
        target = input_dir / f"{safe_name}.html"
        if target.exists():
            stats["skipped_duplicate"] += 1
            continue

        if args.in_place:
            html_file.rename(target)
        else:
            shutil.copy2(html_file, target)
        stats["renamed"] += 1

    print(f"\nDone: {stats['renamed']} files processed")
    for reason, count in sorted(stats.items()):
        if count > 0:
            print(f"  {reason}: {count}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
