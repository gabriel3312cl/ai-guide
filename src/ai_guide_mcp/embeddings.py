from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from .config import Settings


class Embedder:
    """Embeddings locales con sentence-transformers; usa la GPU de Apple (MPS) cuando existe."""

    def __init__(self, settings: Settings):
        # Importación diferida: torch tarda en cargar y el servidor MCP solo lo necesita al buscar.
        import torch
        from sentence_transformers import SentenceTransformer

        settings.model_cache.mkdir(parents=True, exist_ok=True)
        self.settings = settings
        device = "mps" if torch.backends.mps.is_available() else "cpu"
        self._model = SentenceTransformer(settings.model_name, device=device, cache_folder=str(settings.model_cache))
        self._model.max_seq_length = settings.max_tokens
        if device == "mps":
            self._model.half()
        # Los modelos E5 exigen prefijos distintos para consultas y pasajes.
        self._e5 = "e5" in settings.model_name.lower()

    def _encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        vectors = self._model.encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)

    def passages(self, texts: Iterable[str], batch_size: int = 32) -> Iterable[np.ndarray]:
        prefix = "passage: " if self._e5 else ""
        batch: list[str] = []
        for text in texts:
            batch.append(prefix + text)
            if len(batch) == batch_size * 8:
                yield from self._encode(batch, batch_size)
                batch = []
        if batch:
            yield from self._encode(batch, batch_size)

    def query(self, text: str) -> np.ndarray:
        return self._encode([("query: " if self._e5 else "") + text], 1)[0]


class Reranker:
    """Cross-encoder que reordena los candidatos leyendo consulta y pasaje juntos."""

    def __init__(self, settings: Settings):
        import torch
        from sentence_transformers import CrossEncoder

        device = "mps" if torch.backends.mps.is_available() else "cpu"
        self._model = CrossEncoder(
            settings.reranker_name, device=device, max_length=settings.max_tokens, cache_folder=str(settings.model_cache)
        )
        if device == "mps":
            self._model.model.half()

    def scores(self, query: str, passages: list[str]) -> list[float]:
        pairs = [(query, passage) for passage in passages]
        return [float(score) for score in self._model.predict(pairs, batch_size=16, show_progress_bar=False)]
