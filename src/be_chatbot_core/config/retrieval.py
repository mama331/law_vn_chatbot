from __future__ import annotations

import os

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .embedding import QdrantSettings


@dataclass
class RetrievalSettings:
    chunks_file: Path = Path("data/embeddings/chunks.jsonl")
    model: str = "text-embedding-3-large"
    dimensions: int | None = None
    top_k: int = 5
    candidate_k: int = 40
    hybrid: bool = True
    dedupe: bool = True
    vector_weight: float = 0.78
    keyword_weight: float = 0.22
    qdrant: QdrantSettings = field(default_factory=QdrantSettings)


def load_retrieval_settings(path: Path) -> RetrievalSettings:
    with path.open("r", encoding="utf-8") as file:
        raw: dict[str, Any] = yaml.safe_load(file) or {}

    dimensions = raw.get("dimensions", RetrievalSettings.dimensions)
    qdrant_raw = raw.get("qdrant", {}) or {}
    return RetrievalSettings(
        chunks_file=Path(raw.get("chunks_file", RetrievalSettings.chunks_file)),
        model=os.environ.get("AI_EMBEDDING_MODEL") or str(raw.get("model", RetrievalSettings.model)),
        dimensions=int(os.environ.get("AI_EMBEDDING_DIMENSIONS") or dimensions) if (os.environ.get("AI_EMBEDDING_DIMENSIONS") or dimensions) else None,
        top_k=int(raw.get("top_k", RetrievalSettings.top_k)),
        candidate_k=int(raw.get("candidate_k", RetrievalSettings.candidate_k)),
        hybrid=bool(raw.get("hybrid", RetrievalSettings.hybrid)),
        dedupe=bool(raw.get("dedupe", RetrievalSettings.dedupe)),
        vector_weight=float(raw.get("vector_weight", RetrievalSettings.vector_weight)),
        keyword_weight=float(raw.get("keyword_weight", RetrievalSettings.keyword_weight)),
        qdrant=QdrantSettings(
            collection_name=str(qdrant_raw.get("collection_name", QdrantSettings.collection_name)),
            url_env=str(qdrant_raw.get("url_env", QdrantSettings.url_env)),
            api_key_env=str(qdrant_raw.get("api_key_env", QdrantSettings.api_key_env)),
        ),
    )
