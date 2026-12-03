"""Export ICSC field chunks and source hashes. BM25 is built in memory at startup."""

from chemsafety.config import load_settings
from chemsafety.corpus import Corpus


def main() -> None:
    settings = load_settings()
    corpus = Corpus.load(
        settings.paths["substances"], settings.paths["raw_sds"] / "ILO", settings.retrieval["chunk_max_chars"]
    )
    corpus.write_index(settings.paths["chunks"])
    print(f"Documents: {len(corpus.records)}; chunks: {len(corpus.chunks)}")
    print(settings.paths["chunks"])


if __name__ == "__main__":
    main()
