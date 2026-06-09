from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from openai import OpenAI
from qdrant_client import QdrantClient
from qdrant_client.http import models
from tqdm import tqdm

from ..chunking import Chunk
from ..config.embedding import EmbeddingSettings
from ..infrastructure import build_qdrant_client


class OpenAIEmbedder:
    def __init__(self, settings: EmbeddingSettings) -> None:
        self.settings = settings
        self.client = OpenAI()

    def embed_chunks(self, chunks: Iterable[Chunk], output_path: Path) -> int:
        chunk_list = list(chunks)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        written = 0

        with output_path.open("w", encoding="utf-8") as file:
            for start in tqdm(range(0, len(chunk_list), self.settings.batch_size), desc="Embedding chunks"):
                batch = chunk_list[start : start + self.settings.batch_size]
                request = {
                    "model": self.settings.model,
                    "input": [chunk.text for chunk in batch],
                }
                if self.settings.dimensions is not None:
                    request["dimensions"] = self.settings.dimensions

                response = self.client.embeddings.create(**request)
                vectors = [item.embedding for item in response.data]

                for chunk, vector in zip(batch, vectors, strict=True):
                    row = asdict(chunk)
                    row["embedding_model"] = self.settings.model
                    row["embedding_dimensions"] = len(vector)
                    row["embedding"] = vector
                    file.write(json.dumps(row, ensure_ascii=False) + "\n")
                    written += 1

        return written

    def embed_to_qdrant(self, chunks: Iterable[Chunk]) -> int:
        chunk_list = list(chunks)
        if not chunk_list:
            return 0

        qdrant_url = os.environ.get(self.settings.qdrant.url_env)
        qdrant_api_key = os.environ.get(self.settings.qdrant.api_key_env)
        if not qdrant_url:
            raise RuntimeError(f"Missing {self.settings.qdrant.url_env} in environment.")

        client = build_qdrant_client(qdrant_url, qdrant_api_key)
        written = 0
        collection_ready = False

        for start in tqdm(range(0, len(chunk_list), self.settings.batch_size), desc="Embedding + upserting"):
            batch = chunk_list[start : start + self.settings.batch_size]
            request = {
                "model": self.settings.model,
                "input": [chunk.text for chunk in batch],
            }
            if self.settings.dimensions is not None:
                request["dimensions"] = self.settings.dimensions

            response = self.client.embeddings.create(**request)
            vectors = [item.embedding for item in response.data]

            if not collection_ready:
                self._ensure_collection(client, len(vectors[0]))
                collection_ready = True

            points = [
                models.PointStruct(
                    id=self._point_id(chunk),
                    vector=vector,
                    payload=self._payload(chunk, len(vector)),
                )
                for chunk, vector in zip(batch, vectors, strict=True)
            ]
            self._upsert_with_retry(client, points)
            written += len(points)

        return written

    def _ensure_collection(self, client: QdrantClient, vector_size: int) -> None:
        distance = getattr(models.Distance, self.settings.qdrant.distance.upper())
        collection_name = self.settings.qdrant.collection_name

        if self.settings.qdrant.recreate_collection:
            client.recreate_collection(
                collection_name=collection_name,
                vectors_config=models.VectorParams(size=vector_size, distance=distance),
            )
            return

        if not client.collection_exists(collection_name):
            client.create_collection(
                collection_name=collection_name,
                vectors_config=models.VectorParams(size=vector_size, distance=distance),
            )

    def _payload(self, chunk: Chunk, vector_size: int) -> dict:
        payload = asdict(chunk)
        payload["embedding_model"] = self.settings.model
        payload["embedding_dimensions"] = vector_size
        return payload

    def _upsert_with_retry(self, client: QdrantClient, points: list[models.PointStruct]) -> None:
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                client.upsert(
                    collection_name=self.settings.qdrant.collection_name,
                    points=points,
                    wait=self.settings.qdrant.wait,
                )
                return
            except Exception as error:
                last_error = error
                if attempt == 3:
                    break
                time.sleep(2**attempt)

        if last_error:
            raise last_error

    def _point_id(self, chunk: Chunk) -> str:
        return str(uuid.UUID(chunk.chunk_id))
