from __future__ import annotations

import argparse
import logging
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from time import perf_counter

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from .api_settings import load_api_settings
from .ask_cache import QdrantSemanticAskCache, RedisAskCache
from .conversation_memory import ConversationTurn, RedisConversationMemory
from .rag import RAGAnswer, VBPLRAG
from .rag_settings import RAGSettings, load_rag_settings
from .retrieval_settings import load_retrieval_settings
from .retriever import QdrantRetriever, SearchResult


logger = logging.getLogger("uvicorn.error")


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=20)


class SourceResponse(BaseModel):
    index: int
    score: float
    document_title: str
    article: str
    section: str
    source_url: str
    chunk_id: str


class SearchResultResponse(BaseModel):
    chunk_id: str
    score: float
    vector_score: float
    keyword_score: float
    document_title: str
    article: str
    section: str
    source_url: str
    text: str


class SearchResponse(BaseModel):
    results: list[SearchResultResponse]


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=20)
    session_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceResponse]


class ConversationClearResponse(BaseModel):
    session_id: str
    cleared: bool


class AppState:
    def __init__(self, rag_settings: RAGSettings) -> None:
        retrieval_settings = load_retrieval_settings(rag_settings.retrieval_config)
        retrieval_settings.top_k = rag_settings.top_k
        self.retriever = QdrantRetriever(retrieval_settings)
        self.rag = VBPLRAG(rag_settings, self.retriever)
        self.ask_cache = RedisAskCache()
        self.semantic_ask_cache = QdrantSemanticAskCache(self.retriever.qdrant)
        self.conversation_memory = RedisConversationMemory()
        self.ask_cache_namespace = (
            f"{rag_settings.answer_model}:{retrieval_settings.qdrant.collection_name}"
        )


def create_app(rag_config: Path = Path("config/rag.yaml")) -> FastAPI:
    load_dotenv(".env")
    rag_settings = load_rag_settings(rag_config)
    state = AppState(rag_settings)

    app = FastAPI(
        title="VBPL RAG API",
        version="0.1.0",
        description="Search and ask questions over crawled Vietnamese legal documents.",
    )

    @lru_cache(maxsize=1)
    def get_state() -> AppState:
        return state

    @app.middleware("http")
    async def log_request_latency(request: Request, call_next):
        started = perf_counter()
        response = await call_next(request)
        logger.info(
            "event=http_latency method=%s path=%s status=%d total_ms=%.2f",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms(started),
        )
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/search", response_model=SearchResponse)
    def search(
        request: SearchRequest,
        app_state: AppState = Depends(get_state),
    ) -> SearchResponse:
        try:
            results = app_state.retriever.search(request.query, top_k=request.top_k)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        return SearchResponse(results=[search_result_to_response(result) for result in results])

    @app.post("/ask", response_model=AskResponse)
    def ask(
        request: AskRequest,
        app_state: AppState = Depends(get_state),
    ) -> AskResponse:
        top_k = request.top_k or app_state.rag.settings.top_k
        conversation = (
            app_state.conversation_memory.get(request.session_id)
            if request.session_id
            else []
        )
        cache_key = None
        query_vector: tuple[float, ...] | None = None
        if not request.session_id:
            cache_key = app_state.ask_cache.make_key(
                app_state.ask_cache_namespace,
                request.question,
                top_k,
            )
            cached = app_state.ask_cache.get(cache_key)
            if cached is not None:
                logger.info("event=ask_cache_hit")
                return AskResponse.model_validate_json(cached)
            logger.info("event=ask_cache_miss enabled=%s", app_state.ask_cache.enabled)
            if app_state.semantic_ask_cache.enabled:
                semantic_started = perf_counter()
                query_vector = app_state.retriever.embed_query(request.question)
                semantic_hit = app_state.semantic_ask_cache.get(
                    app_state.ask_cache_namespace,
                    request.question,
                    top_k,
                    query_vector,
                )
                if semantic_hit is not None:
                    logger.info(
                        "event=semantic_ask_cache_hit score=%.4f total_ms=%.2f cached_question=%s",
                        semantic_hit.score,
                        elapsed_ms(semantic_started),
                        semantic_hit.cached_question,
                    )
                    app_state.ask_cache.set(cache_key, semantic_hit.response_json)
                    return AskResponse.model_validate_json(semantic_hit.response_json)
                logger.info(
                    "event=semantic_ask_cache_miss enabled=True total_ms=%.2f",
                    elapsed_ms(semantic_started),
                )
        else:
            logger.info(
                "event=conversation_memory_load enabled=%s session_id=%s turn_count=%d",
                app_state.conversation_memory.enabled,
                request.session_id,
                len(conversation),
            )

        try:
            answer = app_state.rag.ask(
                request.question,
                top_k=top_k,
                conversation=conversation,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        response = answer_to_response(answer)
        if cache_key is not None:
            response_json = response.model_dump_json()
            app_state.ask_cache.set(cache_key, response_json)
            if query_vector is not None:
                app_state.semantic_ask_cache.set(
                    app_state.ask_cache_namespace,
                    request.question,
                    top_k,
                    query_vector,
                    response_json,
                )
        if request.session_id:
            app_state.conversation_memory.append(
                request.session_id,
                ConversationTurn(question=request.question, answer=response.answer),
            )
        return response

    @app.delete("/conversations/{session_id}", response_model=ConversationClearResponse)
    def clear_conversation(
        session_id: str,
        app_state: AppState = Depends(get_state),
    ) -> ConversationClearResponse:
        return ConversationClearResponse(
            session_id=session_id,
            cleared=app_state.conversation_memory.clear(session_id),
        )

    return app


def search_result_to_response(result: SearchResult) -> SearchResultResponse:
    payload = result.payload
    return SearchResultResponse(
        chunk_id=str(payload.get("chunk_id", result.chunk_id)),
        score=result.score,
        vector_score=result.vector_score,
        keyword_score=result.keyword_score,
        document_title=str(payload.get("document_title", "")),
        article=str(payload.get("article", "")),
        section=str(payload.get("section", "")),
        source_url=str(payload.get("source_url", "")),
        text=str(payload.get("text", "")),
    )


def answer_to_response(answer: RAGAnswer) -> AskResponse:
    return AskResponse(
        answer=answer.answer,
        sources=[SourceResponse(**asdict(source)) for source in answer.sources],
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the VBPL RAG FastAPI service.")
    parser.add_argument(
        "--config",
        default="config/api.yaml",
        help="Path to API YAML config. Default: config/api.yaml",
    )
    parser.add_argument("--host", help="Override host from config.")
    parser.add_argument("--port", type=int, help="Override port from config.")
    parser.add_argument("--workers", type=int, help="Override worker count from config.")
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn reload.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    settings = load_api_settings(Path(args.config))
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    if args.workers:
        settings.workers = args.workers

    uvicorn.run(
        "be_chatbot_core.api:create_app",
        host=settings.host,
        port=settings.port,
        reload=args.reload,
        workers=settings.workers,
        factory=True,
        log_level="info",
        app_dir="src",
    )


def elapsed_ms(started: float) -> float:
    return (perf_counter() - started) * 1000


if __name__ == "__main__":
    main()
