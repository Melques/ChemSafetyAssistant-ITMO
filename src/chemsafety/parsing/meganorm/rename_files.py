#!/usr/bin/env python3
"""Rename downloaded Meganorm files using the subject found in each GOST document header."""

import os
import re
import shlex
from pathlib import Path

RAW_DIR = Path(__file__).resolve().parents[4] / "data" / "raw" / "meganorm"

SUBTITLE_STARTERS = ["МЕТОД", "МЕТОДИКА", "ПРИГОТОВЛЕНИЕ", "ПРАВИЛА", "ТРЕБОВАНИЯ"]

SKIP_WORDS = {
    "ГОСТ", "СОЮЗА", "ССР",
    "КОМИТЕТ", "СТАНДАРТИЗАЦИИ", "МЕТРОЛОГИИ",
    "ИЗДАНИЕ", "ОФИЦИАЛЬНОЕ",
    "ДАТА", "ВВЕДЕНИЯ", "СРОК", "ДЕЙСТВИЯ",
    "ГРУППА", "УДК",
    "ОКСТУ", "ОКОТУ", "ОКОП", "МКК", "МКC",
    "ИЗДАТЕЛЬСТВО", "СОВЕТ",
}

SKIP_STARTS = [
    "ОКСТУ", "ОКОТУ", "ОКОП", "МКК", "МКC",
    "УДК", "ГРУППА",
    "ДАТА", "СРОК",
    "ИЗДАНИЕ",
    "МОСКВА",
]

def normalize_text(text, aggressive=False):
    """Remove OCR artifacts: extra spaces between letters.
    
    If aggressive=True, remove ALL spaces between uppercase letters.
    Otherwise, only remove multiple spaces (2+).
    """
    if aggressive:
        text = re.sub(r'([А-ЯЁ])\s+([А-ЯЁ])', r'\1\2', text)
        text = re.sub(r'([а-яё])\s+([а-яё])', r'\1\2', text)
    else:
        # Only collapse repeated spaces in OCR-split letters.
        text = re.sub(r'([А-ЯЁ])\s{2,}([А-ЯЁ])', r'\1\2', text)
        text = re.sub(r'([а-яё])\s{2,}([а-яё])', r'\1\2', text)
    
    text = re.sub(r'\s+([А-ЯЁ]+)\s*-\s*', r'\1-', text)
    text = re.sub(r'-\s*([А-ЯЁ]+)\s+', r'-\1 ', text)
    
    # Correct OCR substitutions only between Cyrillic letters.
    text = re.sub(r'([А-ЯЁа-яё])1([А-ЯЁа-яё])', r'\1П\2', text)
    text = re.sub(r'([А-ЯЁа-яё])I([А-ЯЁа-яё])', r'\1И\2', text)
    
    return text

def is_ocr_garbled(line):
    """Check if a line is garbled by OCR (too many spaces between characters)."""
    stripped = line.strip()
    if not stripped:
        return False
    space_count = stripped.count(' ')
    letter_count = sum(1 for c in stripped if c.isalpha())
    if letter_count == 0:
        return False
    space_ratio = space_count / (space_count + letter_count)
    return space_ratio > 0.3

def normalize_line(line):
    """Normalize a single line for matching (default mode, not aggressive)."""
    return normalize_text(line, aggressive=False)

def looks_like_subject(line):
    """Check if a line looks like a document subject/title."""
    stripped = line.strip()
    if not stripped:
        return False
    if len(stripped) < 2:
        return False
    
    upper = stripped.upper()
    
    for prefix in SKIP_STARTS:
        if upper.startswith(prefix):
            return False
    
    if stripped in ("ГОСТ", "СТАНДАРТ", "МЕЖГОСУДАРСТВЕННЫЙ", "ГОСУДАРСТВЕННЫЙ"):
        return False
    if upper in ("СОЮЗА ССР", "ГОСУДАРСТВЕННЫЙ СТАНДАРТ", "МЕЖГОСУДАРСТВЕННЫЙ СТАНДАРТ"):
        return False
    
    words = stripped.split()
    for word in words:
        word_clean = word.upper().strip(".,;:()[]{}'-")
        if word_clean in SKIP_WORDS:
            return False
        if re.match(r'^ГОСТ\s+\d', word_clean):
            return False
    
    alpha_chars = [c for c in stripped if c.isalpha()]
    if alpha_chars:
        upper_count = sum(1 for c in alpha_chars if c.isupper())
        if upper_count / len(alpha_chars) < 0.5:
            return False
    
    if re.match(r'^[\d\.\-\s\:\(\)]+$', stripped):
        return False
    
    return True

def is_subtitle_line(line):
    """Check if line is a subtitle (method description) - starts with subtitle keywords."""
    stripped = line.strip()
    if not stripped:
        return False
    upper = stripped.upper()
    for starter in SUBTITLE_STARTERS:
        if upper.startswith(starter):
            return True
    return False

def is_gost_line(line):
    """Recognize a GOST reference, including common OCR spacing."""
    stripped = line.strip()
    if re.match(r'^ГОСТ\s+\d', stripped.upper()):
        return True
    no_spaces = stripped.replace(' ', '')
    return bool(re.match(r'^ГОСТ\s*\d', no_spaces.upper()))

def is_marker_line(line):
    """Check if line is a standard marker line."""
    upper = line.upper().replace(' ', '')
    # Normalize a common OCR substitution in the marker.
    upper_fuzzy = upper.replace('И', 'Й')
    return any(m.replace(' ', '') in upper_fuzzy for m in [
        "ГОСУДАРСТВЕННЫЙСТАНДАРТ",
        "МЕЖГОСУДАРСТВЕННЫЙСТАНДАРТ",
        "ГОСУДАРСТВЕННЫЙСТАНДАРТСОЮЗАССР",
        "МЕЖГОСУДАРСТВЕННЫЙСТАНДАРТ",
    ])

def is_standalone_standard_line(line):
    """Check for the closing word of a split standard marker."""
    stripped = line.strip().upper().replace(' ', '')
    return stripped == 'СТАНДАРТ'

def is_split_marker(lines, idx):
    """Check whether the first part of a split standard marker occurs within three lines."""
    if not is_standalone_standard_line(lines[idx]):
        return False
    for prev in range(max(0, idx - 3), idx):
        prev_normalized = normalize_text(lines[prev], aggressive=False)
        prev_upper = prev_normalized.upper().replace(' ', '').replace('И', 'Й')
        if any(m in prev_upper for m in ['ГОСУДАРСТВЕННЫЙ', 'МЕЖГОСУДАРСТВЕННЫЙ']):
            return True
    return False

def extract_subject(lines):
    """Extract the main subject from the first ~35 lines of a document."""
    normalized = [normalize_line(l) for l in lines]
    
    marker_positions = []
    for i, line in enumerate(normalized):
        if is_marker_line(line):
            marker_positions.append(i)
        elif is_split_marker(lines, i):
            marker_positions.append(i)
    
    if not marker_positions:
        return None
    
    marker_idx = marker_positions[0]
    
    # The subject usually follows within three lines, with possible intervening boilerplate.
    for search_start in range(marker_idx + 1, min(marker_idx + 9, len(lines))):
        line = lines[search_start].strip()
        norm_line = normalized[search_start].strip()
        if not line:
            continue
        
        if is_subtitle_line(line) or is_subtitle_line(norm_line):
            continue
        if is_gost_line(line) or is_gost_line(norm_line):
            continue
        if is_marker_line(line) or is_marker_line(norm_line):
            continue
        if norm_line.upper() in ("СОЮЗА ССР",):
            continue
        
        if looks_like_subject(line):
            subject_parts = [norm_line]
            for next_idx in range(search_start + 1, min(search_start + 4, len(lines))):
                next_line = lines[next_idx].strip()
                next_norm = normalized[next_idx].strip()
                if not next_line:
                    continue
                if is_subtitle_line(next_line) or is_subtitle_line(next_norm):
                    break
                if is_gost_line(next_line) or is_gost_line(next_norm):
                    break
                if is_marker_line(next_line) or is_marker_line(next_norm):
                    break
                if looks_like_subject(next_line):
                    subject_parts.append(next_norm)
                else:
                    break
            
            subject = " ".join(subject_parts)
            subject = re.sub(r'\s{2,}', ' ', subject).strip()
            return subject
    
    candidates = []
    for i in range(min(30, len(lines))):
        line = lines[i].strip()
        norm_line = normalized[i].strip()
        if not line:
            continue
        if is_subtitle_line(line) or is_subtitle_line(norm_line):
            continue
        if is_gost_line(line) or is_gost_line(norm_line):
            continue
        if is_marker_line(line) or is_marker_line(norm_line):
            continue
        if norm_line.upper() in ("СОЮЗА ССР",):
            continue
        if looks_like_subject(line):
            candidates.append(norm_line)
    
    if candidates:
        best = max(candidates, key=len)
        best = re.sub(r'\s{2,}', ' ', best).strip()
        return best
    
    return None

def sanitize_filename(name):
    """Create a safe filename from the subject."""
    name = re.sub(r'\s+', ' ', name).strip()
    name = re.sub(r'[<>:"/\\|?*]', '', name)
    name = re.sub(r'\s+', ' ', name).strip()
    if len(name) > 150:
        name = name[:147] + "..."
    return name

def main():
    txt_files = sorted(RAW_DIR.glob("*.txt"))
    print(f"Found {len(txt_files)} files to process\n")
    
    results = {"renamed": 0, "skipped": 0, "error": 0, "duplicates": 0}
    used_names = set()
    rename_map = []
    problem_files = []
    
    for filepath in txt_files:
        try:
            with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()[:35]
            
            subject = extract_subject(lines)
            
            if not subject:
                print(f"  SKIP: {filepath.name}")
                problem_files.append(filepath.name)
                results["skipped"] += 1
                continue
            
            new_name = sanitize_filename(subject) + ".txt"
            
            if not new_name or new_name == ".txt":
                print(f"  SKIP (empty name): {filepath.name}")
                problem_files.append(filepath.name)
                results["skipped"] += 1
                continue
            
            original_name = new_name
            if new_name in used_names:
                base = new_name.rsplit('.txt', 1)[0]
                counter = 1
                while new_name in used_names:
                    new_name = f"{base}_{counter}.txt"
                    counter += 1
                results["duplicates"] += 1
            
            used_names.add(new_name)
            rename_map.append((filepath, new_name, original_name if original_name != new_name else None))
            results["renamed"] += 1
            
        except Exception as e:
            print(f"  ERROR: {filepath.name}: {e}")
            results["error"] += 1
    
    print(f"\n{'='*60}")
    print(f"SUMMARY")
    print(f"{'='*60}")
    print(f"Total files: {len(txt_files)}")
    print(f"Renamed:     {results['renamed']}")
    print(f"Skipped:     {results['skipped']}")
    print(f"Errors:      {results['error']}")
    print(f"Duplicates:  {results['duplicates']}")
    
    if problem_files:
        print(f"\nSKIPPED FILES ({len(problem_files)}):")
        for pf in problem_files[:20]:
            print(f"  - {pf}")
        if len(problem_files) > 20:
            print(f"  ... and {len(problem_files)-20} more")
    
    print(f"\n{'='*60}")
    print(f"SAMPLE RENAMES (first 40):")
    print(f"{'='*60}")
    for old, new, dup in rename_map[:40]:
        dup_note = " (DUPLICATE)" if dup else ""
        print(f"  {old.name:40s} -> {new}{dup_note}")
    
    print(f"\n{'='*60}")
    print(f"LAST 10 RENAMES:")
    print(f"{'='*60}")
    for old, new, dup in rename_map[-10:]:
        dup_note = " (DUPLICATE)" if dup else ""
        print(f"  {old.name:40s} -> {new}{dup_note}")
    
    unique_subjects = set()
    for _, new, _ in rename_map:
        base = re.sub(r'_\d+\.txt$', '.txt', new)
        unique_subjects.add(base)
    print(f"\nUnique subjects: {len(unique_subjects)}")
    
    subject_counts = {}
    for _, new, _ in rename_map:
        base = re.sub(r'_\d+\.txt$', '.txt', new)
        subject_counts[base] = subject_counts.get(base, 0) + 1
    
    print(f"\nTOP 20 SUBJECTS:")
    for subj, count in sorted(subject_counts.items(), key=lambda x: -x[1])[:20]:
        print(f"  {count:4d}x  {subj}")
    
    script_path = RAW_DIR / "rename_script.sh"
    with open(script_path, 'w', encoding='utf-8') as f:
        f.write("#!/bin/bash\n")
        f.write(f"# Auto-generated rename script ({len(rename_map)} files)\n\n")
        f.write('script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 1\n\n')
        for old, new, _ in rename_map:
            old_name = shlex.quote(old.name)
            new_name = shlex.quote(new)
            f.write(f'mv -- "$script_dir/"{old_name} "$script_dir/"{new_name}\n')
    os.chmod(script_path, 0o755)
    
    print(f"\nRename script written to: {script_path}")
    print("To execute: bash rename_script.sh")
    
    return rename_map

if __name__ == "__main__":
    main()
