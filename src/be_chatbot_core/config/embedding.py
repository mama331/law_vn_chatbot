from __future__ import annotations

import os

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class QdrantSettings:
    collection_name: str = "vbpl_law_chunks"
    url_env: str = "QDRANT_URL"
    api_key_env: str = "QDRANT_API_KEY"
    distance: str = "Cosine"
    recreate_collection: bool = False
    wait: bool = True


@dataclass
class EmbeddingSettings:
    input_dir: Path = Path("data/vbpl_md")
    output_dir: Path = Path("data/embeddings")
    model: str = "text-embedding-3-large"
    dimensions: int | None = None
    max_tokens: int = 900
    overlap_tokens: int = 120
    min_chunk_chars: int = 180
    batch_size: int = 64
    chunks_file: str = "chunks.jsonl"
    embeddings_file: str = "embeddings.jsonl"
    target: str = "qdrant"
    qdrant: QdrantSettings = field(default_factory=QdrantSettings)


def load_embedding_settings(path: Path) -> EmbeddingSettings:
    with path.open("r", encoding="utf-8") as file:
        raw: dict[str, Any] = yaml.safe_load(file) or {}

    dimensions = raw.get("dimensions", EmbeddingSettings.dimensions)
    qdrant_raw = raw.get("qdrant", {}) or {}
    return EmbeddingSettings(
        input_dir=Path(raw.get("input_dir", EmbeddingSettings.input_dir)),
        output_dir=Path(raw.get("output_dir", EmbeddingSettings.output_dir)),
        model=os.environ.get("AI_EMBEDDING_MODEL") or str(raw.get("model", EmbeddingSettings.model)),
        dimensions=int(os.environ.get("AI_EMBEDDING_DIMENSIONS") or dimensions) if (os.environ.get("AI_EMBEDDING_DIMENSIONS") or dimensions) else None,
        max_tokens=int(raw.get("max_tokens", EmbeddingSettings.max_tokens)),
        overlap_tokens=int(raw.get("overlap_tokens", EmbeddingSettings.overlap_tokens)),
        min_chunk_chars=int(raw.get("min_chunk_chars", EmbeddingSettings.min_chunk_chars)),
        batch_size=int(raw.get("batch_size", EmbeddingSettings.batch_size)),
        chunks_file=str(raw.get("chunks_file", EmbeddingSettings.chunks_file)),
        embeddings_file=str(raw.get("embeddings_file", EmbeddingSettings.embeddings_file)),
        target=str(raw.get("target", EmbeddingSettings.target)),
        qdrant=QdrantSettings(
            collection_name=str(qdrant_raw.get("collection_name", QdrantSettings.collection_name)),
            url_env=str(qdrant_raw.get("url_env", QdrantSettings.url_env)),
            api_key_env=str(qdrant_raw.get("api_key_env", QdrantSettings.api_key_env)),
            distance=str(qdrant_raw.get("distance", QdrantSettings.distance)),
            recreate_collection=bool(qdrant_raw.get("recreate_collection", QdrantSettings.recreate_collection)),
            wait=bool(qdrant_raw.get("wait", QdrantSettings.wait)),
        ),
    )
