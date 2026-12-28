"""Splits the help centre into passages and searches them with FAISS."""

import re
from functools import lru_cache
from pathlib import Path

import faiss
import numpy as np

from backend.agents.schemas import Passage
from backend.rag.embeddings import Embedder, make_embedder

KB_DIR = Path(__file__).parent / "knowledge_base"


def load_passages(directory: Path = KB_DIR) -> list[Passage]:
    """One passage per `##` section. Sections are short and each covers one topic, so
    they keep an answer whole where fixed-size chunks would cut it in two."""
    passages = []
    for path in sorted(directory.glob("*.md")):
        for section in path.read_text(encoding="utf-8").split("\n## ")[1:]:
            title, _, body = section.partition("\n")
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            passages.append(
                Passage(id=f"{path.stem}/{slug}", title=title.strip(), text=body.strip(), score=0)
            )
    return passages


class KnowledgeBase:
    def __init__(self, embedder: Embedder, passages: list[Passage] | None = None):
        self.embedder = embedder
        self.passages = passages or load_passages()
        texts = [f"{p.title}. {p.text}" for p in self.passages]
        embedder.fit(texts)
        vectors = np.asarray(embedder.encode(texts), dtype="float32")
        # Vectors have length 1, so the inner product is the cosine similarity.
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(vectors)

    def search(self, query: str, k: int = 3, *, min_score: float | None = None) -> list[Passage]:
        threshold = self.embedder.min_score if min_score is None else min_score
        vector = np.asarray(self.embedder.encode([query]), dtype="float32")
        scores, positions = self.index.search(vector, min(k, len(self.passages)))
        return [
            self.passages[i].model_copy(update={"score": round(float(score), 3)})
            for score, i in zip(scores[0], positions[0], strict=True)
            if score >= threshold
        ]


@lru_cache
def get_knowledge_base() -> KnowledgeBase:
    return KnowledgeBase(make_embedder())
