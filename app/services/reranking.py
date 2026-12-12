import math
from threading import Lock
from typing import Any

from app.config import settings


_model: Any | None = None
_model_lock = Lock()


def _get_model() -> Any:
    global _model

    if _model is None:
        with _model_lock:
            if _model is None:
                from sentence_transformers import CrossEncoder

                _model = CrossEncoder(settings.reranker_model_name, device="cpu")

    return _model


def rerank(post_text: str, agent_profiles: list[str]) -> list[float]:
    if not agent_profiles:
        return []

    logits = _get_model().predict(
        [(post_text, profile) for profile in agent_profiles],
        batch_size=16,
        show_progress_bar=False,
    )
    scores: list[float] = []
    for logit in logits:
        value = float(logit)
        if value >= 0:
            score = 1.0 / (1.0 + math.exp(-value))
        else:
            exponential = math.exp(value)
            score = exponential / (1.0 + exponential)
        scores.append(score)

    return scores
