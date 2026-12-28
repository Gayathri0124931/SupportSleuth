"""Turns text into vectors.

Sentence Transformers understands meaning ("my parcel never came" is close to "late
delivery") and is the backend to use. TF-IDF only matches shared words. It is here so the
project still runs where the model cannot be downloaded, and as a baseline to compare with.
"""

import logging
import re
from typing import Protocol

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer

from backend.core.config import get_settings

log = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str
    # Below this cosine similarity a passage is treated as unrelated to the question.
    min_score: float

    def fit(self, texts: list[str]) -> None: ...
    def encode(self, texts: list[str]) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    min_score = 0.30

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # slow import, only when used

        self.model = SentenceTransformer(model_name, device="cpu")
        self.name = model_name

    def fit(self, texts: list[str]) -> None:
        """The model is already trained."""

    def encode(self, texts: list[str]) -> np.ndarray:
        return self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)


class TfidfEmbedder:
    name = "tfidf"
    min_score = 0.18

    def __init__(self):
        # Pieces of words, so that "returning" still matches "return".
        self.vectorizer = TfidfVectorizer(
            sublinear_tf=True, analyzer="char_wb", ngram_range=(3, 5), preprocessor=self._clean
        )

    @staticmethod
    def _clean(text: str) -> str:
        words = re.findall(r"[a-z0-9₹]+", text.lower())
        return " ".join(w for w in words if w not in ENGLISH_STOP_WORDS)

    def fit(self, texts: list[str]) -> None:
        self.vectorizer.fit(texts)

    def encode(self, texts: list[str]) -> np.ndarray:
        return self.vectorizer.transform(texts).toarray().astype("float32")


def make_embedder(backend: str | None = None) -> Embedder:
    settings = get_settings()
    backend = backend or settings.embedding_backend
    if backend == "tfidf":
        return TfidfEmbedder()
    try:
        return SentenceTransformerEmbedder(settings.embedding_model)
    except (ImportError, OSError) as error:
        if backend == "sentence-transformers":
            raise
        log.warning("Sentence Transformers is not available (%s). Using TF-IDF search.", error)
        return TfidfEmbedder()
