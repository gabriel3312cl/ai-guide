from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "intfloat/multilingual-e5-base"
DEFAULT_DIMENSIONS = 768


@dataclass(frozen=True)
class Settings:
    root: Path
    database: Path
    model_cache: Path
    model_name: str = DEFAULT_MODEL
    dimensions: int = DEFAULT_DIMENSIONS
    # El modelo lee como máximo max_tokens; chunk_size (caracteres) debe caber en esa ventana.
    max_tokens: int = 512
    chunk_size: int = 1600
    chunk_overlap: int = 200
    reranker_name: str = "BAAI/bge-reranker-v2-m3"
    # Candidatos fusionados que lee el reranker: más candidatos, mejor acierto y más latencia.
    rerank_pool: int = 40


def get_settings() -> Settings:
    root = Path(os.environ.get("AI_GUIDE_ROOT", PROJECT_ROOT)).resolve()
    database = Path(os.environ.get("AI_GUIDE_DB", root / "data" / "library.sqlite3")).resolve()
    model_cache = Path(os.environ.get("AI_GUIDE_MODEL_CACHE", root / "data" / "models")).resolve()
    return Settings(root=root, database=database, model_cache=model_cache)

