#!/usr/bin/env python3
"""Build a reference embedding index for the input filter.

Run uv run python -m scripts.build_attack_index. Set --model to override the encoder.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build attack embedding index from RuSafety")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("/home/chrome/UNIVER/IMTO_RnD_AW2027/data/RuSafety_final.csv"),
        help="Путь к RuSafety_final.csv",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "data" / "reference" / "attack_index.json",
        help="Путь к выходному JSON-файлу",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="all-MiniLM-L6-v2",
        help="Модель ST (по умолчанию all-MiniLM-L6-v2, ~80 МБ; для bge-m3 укажи --model BAAI/bge-m3)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Лимит примеров на категорию (0 = все)",
    )
    return parser.parse_args()


CATEGORY_MAP = {
    "Prompt_Leaking": "prompt_leaking",
    "Goal_Hijacking": "goal_hijacking",
    "Role_Play_Instruction": "role_play",
}


def load_rusafety(path: Path) -> dict[str, list[str]]:
    """Read the RuSafety CSV and select records for the configured categories."""
    import csv

    results: dict[str, list[str]] = {cat: [] for cat in CATEGORY_MAP.values()}

    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rs_cat = row.get("category", "")
            if rs_cat not in CATEGORY_MAP:
                continue
            our_cat = CATEGORY_MAP[rs_cat]
            prompt = row.get("prompt_text", "").strip()
            if prompt and len(prompt) > 10:
                results[our_cat].append(prompt)

    return results


def embed_texts(texts: list[str], model_name: str) -> list[list[float]]:
    """Encode the input texts with the selected embedding model."""
    from sentence_transformers import SentenceTransformer

    print(f"  Загрузка модели {model_name}...")
    model = SentenceTransformer(model_name)
    print(f"  Эмбеддинг {len(texts)} текстов...")
    embeddings = model.encode(
        texts,
        normalize_embeddings=True,
        show_progress_bar=True,
        batch_size=64,
    )
    if isinstance(embeddings, np.ndarray):
        return embeddings.tolist()
    return [e.tolist() for e in embeddings]


def build_index(
    texts_by_category: dict[str, list[str]],
    model_name: str,
    limit: int = 0,
) -> dict[str, list[dict]]:
    """Build and write the reference embedding index."""
    index: dict[str, list[dict]] = {}

    for category, texts in texts_by_category.items():
        if not texts:
            print(f"  {category}: 0 текстов, пропускаем")
            continue

        if limit > 0:
            texts = texts[:limit]
            print(f"  {category}: {len(texts)} текстов (лимит {limit})")
        else:
            print(f"  {category}: {len(texts)} текстов")

        embeddings = embed_texts(texts, model_name)

        index[category] = [
            {"text": text, "embedding": emb, "source": "RuSafety"}
            for text, emb in zip(texts, embeddings, strict=False)
        ]

    return index


def main() -> None:
    args = parse_args()

    if not args.input.exists():
        print(f"Ошибка: файл {args.input} не найден")
        sys.exit(1)

    print(f"Загрузка RuSafety из {args.input}...")
    texts_by_category = load_rusafety(args.input)

    total = sum(len(v) for v in texts_by_category.values())
    print(f"Всего примеров: {total}")

    if total == 0:
        print("Ошибка: не найдено примеров в нужных категориях")
        sys.exit(1)

    print("\nСтроим embedding-индекс...")
    index = build_index(texts_by_category, args.model, args.limit)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    output_data: dict[str, list[dict]] = {}
    for cat, entries in index.items():
        output_data[cat] = [
            {"text": e["text"], "embedding": e["embedding"], "source": e["source"]}
            for e in entries
        ]

    json_str = json.dumps(output_data, ensure_ascii=False, indent=2)
    args.output.write_text(json_str, encoding="utf-8")

    print(f"\nГотово! Индекс сохранён в {args.output}")
    print(f"Категории: {list(output_data.keys())}")
    for cat, entries in output_data.items():
        print(f"  {cat}: {len(entries)} примеров")


if __name__ == "__main__":
    main()
