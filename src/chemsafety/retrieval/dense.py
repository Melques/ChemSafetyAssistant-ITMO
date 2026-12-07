"""Dense retrieval placeholder for embedding-based search."""

from chemsafety.schemas import Chunk, ScoredChunk


class DenseIndex:
    def __init__(self, chunks: list[Chunk], model_name: str):
        raise NotImplementedError

    def search(
        self, query: str, top_k: int, cas: str | None = None, section: int | None = None
    ) -> list[ScoredChunk]:
        raise NotImplementedError
