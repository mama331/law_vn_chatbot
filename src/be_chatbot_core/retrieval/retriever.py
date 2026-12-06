from __future__ import annotations

import json
import logging
import math
import os
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from heapq import nlargest
from pathlib import Path
from time import perf_counter

from openai import OpenAI
from qdrant_client import QdrantClient

from ..config.retrieval import RetrievalSettings
from ..infrastructure import build_qdrant_client
from ..text_format import clean_text


TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
VIETNAMESE_D = str.maketrans({"đ": "d", "Đ": "D"})
logger = logging.getLogger("uvicorn.error")


@dataclass
class SearchResult:
    chunk_id: str
    score: float
    vector_score: float
    keyword_score: float
    payload: dict


@dataclass(frozen=True)
class KeywordRow:
    payload: dict
    haystack_norm: str
    title_norm: str
    article_norm: str
    document_no_norm: str
    token_counts: Counter[str]


class KeywordIndex:
    def __init__(self, chunks_file: Path) -> None:
        self.rows: list[dict] = []
        if chunks_file.exists():
            with chunks_file.open("r", encoding="utf-8") as file:
                self.rows = [json.loads(line) for line in file if line.strip()]
        self.by_chunk_id = {str(row.get("chunk_id")): row for row in self.rows}
        self.index_rows = [self._index_row(row) for row in self.rows]
        self.postings: dict[str, set[int]] = defaultdict(set)
        for row_index, indexed in enumerate(self.index_rows):
            for token in indexed.token_counts:
                self.postings[token].add(row_index)

    def search(self, query: str, limit: int) -> list[tuple[dict, float]]:
        query_norm = normalize_for_search(query)
        query_tokens = tokenize(query)
        if not query_tokens:
            return []

        candidate_indexes: set[int] = set()
        for token in query_tokens:
            candidate_indexes.update(self.postings.get(token, set()))

        scored: list[tuple[dict, float]] = []
        for row_index in candidate_indexes:
            indexed = self.index_rows[row_index]
            score = 0.0

            if query_norm and query_norm in indexed.haystack_norm:
                score += 6.0

            if query_norm and query_norm in indexed.title_norm:
                score += 30.0
            if query_norm and query_norm in indexed.document_no_norm:
                score += 30.0
            if all(token in indexed.title_norm for token in query_tokens):
                score += 10.0
            if all(token in indexed.document_no_norm for token in query_tokens):
                score += 10.0

            for token in query_tokens:
                token_hits = indexed.token_counts.get(token, 0)
                if token_hits:
                    score += 1.0 + math.log1p(token_hits)
                if token in indexed.title_norm:
                    score += 1.5
                if token in indexed.article_norm:
                    score += 1.25
                if token in indexed.document_no_norm:
                    score += 2.0

            if score > 0:
                scored.append((indexed.payload, score))

        return nlargest(limit, scored, key=lambda item: item[1])

    def _index_row(self, row: dict) -> KeywordRow:
        haystack = " ".join(
            str(row.get(key, ""))
            for key in ("document_title", "document_no", "section", "article", "text")
        )
        return KeywordRow(
            payload=row,
            haystack_norm=normalize_for_search(haystack),
            title_norm=normalize_for_search(str(row.get("document_title", ""))),
            article_norm=normalize_for_search(str(row.get("article", ""))),
            document_no_norm=normalize_for_search(str(row.get("document_no", ""))),
            token_counts=Counter(tokenize(haystack)),
        )


class QdrantRetriever:
    def __init__(self, settings: RetrievalSettings) -> None:
        self.settings = settings
        self.openai = OpenAI()
        qdrant_url = os.environ.get(settings.qdrant.url_env)
        qdrant_api_key = os.environ.get(settings.qdrant.api_key_env) or None
        if not qdrant_url:
            raise RuntimeError(f"Missing {settings.qdrant.url_env} in environment.")
        self.qdrant = build_qdrant_client(qdrant_url, qdrant_api_key)
        self.keyword_index = KeywordIndex(settings.chunks_file) if settings.hybrid else None

    def search(self, query: str, top_k: int | None = None) -> list[SearchResult]:
        total_started = perf_counter()
        top_k = top_k or self.settings.top_k
        candidate_k = max(self.settings.candidate_k, top_k)

        embedding_started = perf_counter()
        cache_hits_before = self.embed_query.cache_info().hits
        query_vector = self.embed_query(query)
        embedding_ms = elapsed_ms(embedding_started)
        embedding_cache_hit = self.embed_query.cache_info().hits > cache_hits_before

        qdrant_started = perf_counter()
        vector_response = self.qdrant.query_points(
            collection_name=self.settings.qdrant.collection_name,
            query=list(query_vector),
            limit=candidate_k,
            with_payload=True,
            with_vectors=False,
        )
        qdrant_ms = elapsed_ms(qdrant_started)

        merge_started = perf_counter()
        merged: dict[str, SearchResult] = {}
        max_vector_score = max((point.score for point in vector_response.points), default=1.0) or 1.0
        for point in vector_response.points:
            payload = dict(point.payload or {})
            chunk_id = str(payload.get("chunk_id") or point.id)
            if self.keyword_index and chunk_id in self.keyword_index.by_chunk_id:
                payload = self.keyword_index.by_chunk_id[chunk_id]
            vector_score = float(point.score or 0.0) / max_vector_score
            merged[chunk_id] = SearchResult(
                chunk_id=chunk_id,
                score=0.0,
                vector_score=vector_score,
                keyword_score=0.0,
                payload=payload,
            )

        keyword_ms = 0.0
        if self.keyword_index:
            keyword_started = perf_counter()
            keyword_hits = self.keyword_index.search(query, candidate_k)
            keyword_ms = elapsed_ms(keyword_started)
            max_keyword_score = max((score for _, score in keyword_hits), default=1.0) or 1.0
            for row, raw_score in keyword_hits:
                chunk_id = str(row.get("chunk_id"))
                keyword_score = raw_score / max_keyword_score
                if chunk_id in merged:
                    merged[chunk_id].keyword_score = max(merged[chunk_id].keyword_score, keyword_score)
                else:
                    merged[chunk_id] = SearchResult(
                        chunk_id=chunk_id,
                        score=0.0,
                        vector_score=0.0,
                        keyword_score=keyword_score,
                        payload=row,
                    )

        for result in merged.values():
            result.score = (
                self.settings.vector_weight * result.vector_score
                + self.settings.keyword_weight * result.keyword_score
            )

        ranked = sorted(merged.values(), key=lambda result: result.score, reverse=True)
        if self.settings.dedupe:
            ranked = dedupe_results(ranked)
        results = ranked[:top_k]
        logger.info(
            "event=retrieval_latency total_ms=%.2f embedding_ms=%.2f embedding_cache_hit=%s "
            "qdrant_ms=%.2f keyword_ms=%.2f merge_ms=%.2f candidate_k=%d result_count=%d",
            elapsed_ms(total_started),
            embedding_ms,
            embedding_cache_hit,
            qdrant_ms,
            keyword_ms,
            max(elapsed_ms(merge_started) - keyword_ms, 0.0),
            candidate_k,
            len(results),
        )
        return results

    @lru_cache(maxsize=512)
    def embed_query(self, query: str) -> tuple[float, ...]:
        request = {"model": self.settings.model, "input": query}
        if self.settings.dimensions is not None:
            request["dimensions"] = self.settings.dimensions
        response = self.openai.embeddings.create(**request)
        return tuple(response.data[0].embedding)


def normalize_for_search(value: str) -> str:
    value = value.translate(VIETNAMESE_D)
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return clean_text(value)


def tokenize(value: str) -> list[str]:
    normalized = normalize_for_search(value)
    return [token for token in TOKEN_RE.findall(normalized) if len(token) >= 2]


def dedupe_results(results: list[SearchResult]) -> list[SearchResult]:
    seen: set[tuple[str, str]] = set()
    deduped: list[SearchResult] = []
    for result in results:
        payload = result.payload
        key = (
            str(payload.get("source_url") or payload.get("source_file") or ""),
            str(payload.get("article") or payload.get("chunk_id") or result.chunk_id),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(result)
    return deduped


def elapsed_ms(started: float) -> float:
    return (perf_counter() - started) * 1000
