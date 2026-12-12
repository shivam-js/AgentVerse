from threading import Lock
from typing import Any

from app.models.agent import EMBEDDING_DIMENSIONS
from app.config import settings


_model: Any | None = None
_model_lock = Lock()


def _get_model() -> Any:
    global _model

    if _model is None:
        with _model_lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(settings.embedding_model_name, device="cpu")

    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    vectors = _get_model().encode(
        texts,
        batch_size=32,
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    results = [[float(value) for value in vector] for vector in vectors]

    for vector in results:
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"Embedding model returned {len(vector)} dimensions; "
                f"expected {EMBEDDING_DIMENSIONS}"
            )

    return results


def embed_text(text: str) -> list[float]:
    return embed_texts([text])[0]
