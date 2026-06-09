from __future__ import annotations

import hashlib
import logging
import os
import time
import uuid
from dataclasses import dataclass

from qdrant_client import QdrantClient
from qdrant_client.http import models
from redis import Redis
from redis.exceptions import RedisError


logger = logging.getLogger("uvicorn.error")


def normalize_cache_question(question: str) -> str:
    return " ".join(question.split()).casefold()


class RedisAskCache:
    def __init__(self) -> None:
        redis_url = os.environ.get("REDIS_URL", "").strip()
        self.ttl_seconds = int(os.environ.get("ASK_CACHE_TTL_SECONDS", "3600"))
        self.version = os.environ.get("ASK_CACHE_VERSION", "v1")
        timeout_seconds = float(os.environ.get("REDIS_SOCKET_TIMEOUT_SECONDS", "1.5"))
        self.client = (
            Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=timeout_seconds,
                socket_timeout=timeout_seconds,
            )
            if redis_url
            else None
        )

    @property
    def enabled(self) -> bool:
        return self.client is not None and self.ttl_seconds > 0

    def make_key(self, namespace: str, question: str, top_k: int) -> str:
        normalized_question = normalize_cache_question(question)
        raw_key = f"{self.version}\n{namespace}\n{top_k}\n{normalized_question}"
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        return f"vbpl:ask:{digest}"

    def get(self, key: str) -> str | None:
        if not self.enabled:
            return None
        try:
            return self.client.get(key)
        except RedisError as exc:
            logger.warning("event=ask_cache_get_error error=%s", exc)
            return None

    def set(self, key: str, value: str) -> None:
        if not self.enabled:
            return
        try:
            self.client.setex(key, self.ttl_seconds, value)
        except RedisError as exc:
            logger.warning("event=ask_cache_set_error error=%s", exc)


@dataclass(frozen=True)
class SemanticCacheHit:
    response_json: str
    score: float
    cached_question: str


class QdrantSemanticAskCache:
    def __init__(self, qdrant: QdrantClient) -> None:
        self.qdrant = qdrant
        self.collection_name = os.environ.get(
            "SEMANTIC_ASK_CACHE_COLLECTION",
            "vbpl_ask_semantic_cache",
        )
        self.version = os.environ.get("SEMANTIC_ASK_CACHE_VERSION", "v1")
        self.ttl_seconds = int(os.environ.get("SEMANTIC_ASK_CACHE_TTL_SECONDS", "3600"))
        self.threshold = float(os.environ.get("SEMANTIC_ASK_CACHE_THRESHOLD", "0.85"))
        self.max_candidates = int(os.environ.get("SEMANTIC_ASK_CACHE_CANDIDATES", "3"))
        self.enabled_flag = os.environ.get("SEMANTIC_ASK_CACHE_ENABLED", "true").lower()
        self._collection_ready = False

    @property
    def enabled(self) -> bool:
        return (
            self.enabled_flag not in {"0", "false", "no", "off"}
            and self.ttl_seconds > 0
            and self.threshold > 0
        )

    def get(
        self,
        namespace: str,
        question: str,
        top_k: int,
        query_vector: tuple[float, ...],
    ) -> SemanticCacheHit | None:
        if not self.enabled:
            return None
        try:
            self._ensure_collection(len(query_vector))
            response = self.qdrant.query_points(
                collection_name=self.collection_name,
                query=list(query_vector),
                query_filter=self._filter(namespace, top_k),
                limit=self.max_candidates,
                with_payload=True,
                with_vectors=False,
            )
        except Exception as exc:
            logger.warning("event=semantic_ask_cache_get_error error=%s", exc)
            return None

        best_score = 0.0
        for point in response.points:
            score = float(point.score or 0.0)
            best_score = max(best_score, score)
            payload = dict(point.payload or {})
            response_json = str(payload.get("response_json", ""))
            if score >= self.threshold and response_json:
                return SemanticCacheHit(
                    response_json=response_json,
                    score=score,
                    cached_question=str(payload.get("question", "")),
                )
        if response.points:
            logger.info(
                "event=semantic_ask_cache_no_match best_score=%.4f threshold=%.4f",
                best_score,
                self.threshold,
            )
        return None

    def set(
        self,
        namespace: str,
        question: str,
        top_k: int,
        query_vector: tuple[float, ...],
        response_json: str,
    ) -> None:
        if not self.enabled:
            return
        now = int(time.time())
        point_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"{self.version}:{namespace}:{top_k}:{normalize_cache_question(question)}",
            )
        )
        payload = {
            "version": self.version,
            "namespace": namespace,
            "top_k": top_k,
            "question": question,
            "normalized_question": normalize_cache_question(question),
            "response_json": response_json,
            "created_at": now,
            "expires_at": now + self.ttl_seconds,
        }
        try:
            self._ensure_collection(len(query_vector))
            self.qdrant.upsert(
                collection_name=self.collection_name,
                points=[
                    models.PointStruct(
                        id=point_id,
                        vector=list(query_vector),
                        payload=payload,
                    )
                ],
                wait=True,
            )
        except Exception as exc:
            logger.warning("event=semantic_ask_cache_set_error error=%s", exc)

    def _ensure_collection(self, vector_size: int) -> None:
        if self._collection_ready:
            return
        if not self.qdrant.collection_exists(self.collection_name):
            self.qdrant.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
            )
        self._collection_ready = True

    def _filter(self, namespace: str, top_k: int) -> models.Filter:
        now = int(time.time())
        return models.Filter(
            must=[
                models.FieldCondition(
                    key="version",
                    match=models.MatchValue(value=self.version),
                ),
                models.FieldCondition(
                    key="namespace",
                    match=models.MatchValue(value=namespace),
                ),
                models.FieldCondition(
                    key="top_k",
                    match=models.MatchValue(value=top_k),
                ),
                models.FieldCondition(
                    key="expires_at",
                    range=models.Range(gte=now),
                ),
            ]
        )
