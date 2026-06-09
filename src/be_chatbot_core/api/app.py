from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict
from functools import lru_cache
from collections.abc import Iterator
from pathlib import Path
from time import perf_counter

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..config.api import load_api_settings
from ..config.rag import load_rag_settings
from ..rag import ConversationTurn, RAGAnswer
from ..rag.service import elapsed_ms
from ..retrieval import SearchResult
from .dependencies import AppContainer
from .schemas import (
    AskRequest,
    AskResponse,
    ConversationClearResponse,
    SearchRequest,
    SearchResponse,
    SearchResultResponse,
    SourceResponse,
)


logger = logging.getLogger("uvicorn.error")


def create_app(rag_config: Path = Path("config/rag.yaml")) -> FastAPI:
    load_dotenv(".env")
    rag_settings = load_rag_settings(rag_config)
    container = AppContainer(rag_settings)

    app = FastAPI(
        title="VBPL RAG API",
        version="0.1.0",
        description="Search and ask questions over crawled Vietnamese legal documents.",
    )

    @lru_cache(maxsize=1)
    def get_container() -> AppContainer:
        return container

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
        app_state: AppContainer = Depends(get_container),
    ) -> SearchResponse:
        try:
            results = app_state.retriever.search(request.query, top_k=request.top_k)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        return SearchResponse(results=[search_result_to_response(result) for result in results])

    @app.post("/ask", response_model=AskResponse)
    def ask(
        request: AskRequest,
        app_state: AppContainer = Depends(get_container),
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

    @app.post("/ask/stream")
    def ask_stream(
        request: AskRequest,
        app_state: AppContainer = Depends(get_container),
    ) -> StreamingResponse:
        return StreamingResponse(
            stream_ask_events(request, app_state),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.delete("/conversations/{session_id}", response_model=ConversationClearResponse)
    def clear_conversation(
        session_id: str,
        app_state: AppContainer = Depends(get_container),
    ) -> ConversationClearResponse:
        return ConversationClearResponse(
            session_id=session_id,
            cleared=app_state.conversation_memory.clear(session_id),
        )

    return app


def stream_ask_events(request: AskRequest, app_state: AppContainer) -> Iterator[str]:
    top_k = request.top_k or app_state.rag.settings.top_k
    conversation = (
        app_state.conversation_memory.get(request.session_id)
        if request.session_id
        else []
    )
    cache_key = None
    query_vector: tuple[float, ...] | None = None
    try:
        yield sse_event("status", {"message": "Đang kiểm tra bộ nhớ đệm..."})
        if not request.session_id:
            cache_key = app_state.ask_cache.make_key(
                app_state.ask_cache_namespace,
                request.question,
                top_k,
            )
            cached = app_state.ask_cache.get(cache_key)
            if cached is not None:
                logger.info("event=ask_stream_cache_hit")
                yield from stream_cached_response(cached)
                return

            logger.info("event=ask_stream_cache_miss enabled=%s", app_state.ask_cache.enabled)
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
                        "event=ask_stream_semantic_cache_hit score=%.4f total_ms=%.2f cached_question=%s",
                        semantic_hit.score,
                        elapsed_ms(semantic_started),
                        semantic_hit.cached_question,
                    )
                    if cache_key is not None:
                        app_state.ask_cache.set(cache_key, semantic_hit.response_json)
                    yield from stream_cached_response(semantic_hit.response_json)
                    return
                logger.info(
                    "event=ask_stream_semantic_cache_miss enabled=True total_ms=%.2f",
                    elapsed_ms(semantic_started),
                )
        else:
            logger.info(
                "event=conversation_memory_load enabled=%s session_id=%s turn_count=%d",
                app_state.conversation_memory.enabled,
                request.session_id,
                len(conversation),
            )

        yield sse_event("status", {"message": "Đang tìm nguồn phù hợp..."})
        prepared = app_state.rag.prepare_answer(
            request.question,
            top_k=top_k,
            conversation=conversation,
        )
        sources = [SourceResponse(**asdict(source)) for source in prepared.sources]
        yield sse_event("sources", {"sources": [source.model_dump() for source in sources]})
        yield sse_event("status", {"message": "Đang soạn câu trả lời..."})

        answer_parts: list[str] = []
        for delta in app_state.rag.stream_prepared_answer(prepared):
            answer_parts.append(delta)
            yield sse_event("delta", {"text": delta})

        response = AskResponse(answer="".join(answer_parts).strip(), sources=sources)
        response_json = response.model_dump_json()
        if cache_key is not None:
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

        yield sse_event("done", response.model_dump())
    except Exception as exc:
        logger.exception("event=ask_stream_error")
        yield sse_event("error", {"message": str(exc)})


def stream_cached_response(response_json: str) -> Iterator[str]:
    response = AskResponse.model_validate_json(response_json)
    yield sse_event("sources", {"sources": [source.model_dump() for source in response.sources]})
    for chunk in chunk_text(response.answer):
        yield sse_event("delta", {"text": chunk})
    yield sse_event("done", response.model_dump())


def chunk_text(text: str, size: int = 80) -> Iterator[str]:
    for start in range(0, len(text), size):
        yield text[start : start + size]


def sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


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
        "be_chatbot_core.api.app:create_app",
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
