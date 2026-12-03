"""Deterministic BM25 with Russian/English stemming and explicit document filters."""

import math
import re
from collections import Counter, defaultdict
from functools import lru_cache

import snowballstemmer

from chemsafety.corpus import FIELD_LABELS
from chemsafety.schemas import Chunk, ScoredChunk

_RU = snowballstemmer.stemmer("russian")
_EN = snowballstemmer.stemmer("english")
_STOP = set("и в во на с со к по из для о об при ли как какие какой что это можно the a of in for is".split())


@lru_cache(maxsize=100_000)
def stem(token: str) -> str:
    return (_RU if re.search("[а-я]", token) else _EN).stemWord(token)


def tokenize(text: str) -> list[str]:
    words = re.findall(r"\d{2,7}-\d{2}-\d|[а-яa-z0-9]+", text.lower().replace("ё", "е"))
    return [stem(w) for w in words if w not in _STOP]


class BM25Index:
    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.lengths = []
        for i, chunk in enumerate(chunks):
            tokens = tokenize(
                f"{chunk.substance} {chunk.cas or ''} {FIELD_LABELS.get(chunk.field, '')} {chunk.text}"
            )
            self.lengths.append(len(tokens))
            for term, freq in Counter(tokens).items():
                self.postings[term].append((i, freq))
        self.average_length = sum(self.lengths) / max(1, len(chunks)) or 1

    def search(
        self,
        query: str,
        top_k: int,
        cas: str | None = None,
        section: int | None = None,
        *,
        doc_ids: set[str] | None = None,
        fields: set[str] | None = None,
    ) -> list[ScoredChunk]:
        if not 1 <= top_k <= 100:
            raise ValueError("top_k must be between 1 and 100")
        scores: dict[int, float] = defaultdict(float)
        n = len(self.chunks)
        for term in set(tokenize(query)):
            entries = self.postings.get(term, [])
            idf = math.log(1 + (n - len(entries) + 0.5) / (len(entries) + 0.5))
            for i, tf in entries:
                c = self.chunks[i]
                if cas is not None and c.cas != cas or section is not None and c.section != section:
                    continue
                if doc_ids is not None and c.doc_id not in doc_ids:
                    continue
                if fields is not None and c.field not in fields:
                    continue
                norm = 1.5 * (1 - 0.75 + 0.75 * self.lengths[i] / self.average_length)
                scores[i] += idf * tf * 2.5 / (tf + norm)
        ranked = sorted(scores, key=lambda i: (-scores[i], self.chunks[i].chunk_id))[:top_k]
        return [ScoredChunk(chunk=self.chunks[i], score=scores[i]) for i in ranked]
