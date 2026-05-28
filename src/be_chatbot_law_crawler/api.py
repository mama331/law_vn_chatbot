from __future__ import annotations

import argparse
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from .api_settings import load_api_settings
from .rag import RAGAnswer, VBPLRAG
from .rag_settings import RAGSettings, load_rag_settings
from .retrieval_settings import load_retrieval_settings
from .retriever import QdrantRetriever, SearchResult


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


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceResponse]


class AppState:
    def __init__(self, rag_settings: RAGSettings) -> None:
        retrieval_settings = load_retrieval_settings(rag_settings.retrieval_config)
        retrieval_settings.top_k = rag_settings.top_k
        self.retriever = QdrantRetriever(retrieval_settings)
        self.rag = VBPLRAG(rag_settings, self.retriever)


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
        original_top_k = app_state.rag.settings.top_k
        if request.top_k is not None:
            app_state.rag.settings.top_k = request.top_k
        try:
            answer = app_state.rag.ask(request.question)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            app_state.rag.settings.top_k = original_top_k

        return answer_to_response(answer)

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
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn reload.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    settings = load_api_settings(Path(args.config))
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port

    uvicorn.run(
        "be_chatbot_law_crawler.api:create_app",
        host=settings.host,
        port=settings.port,
        reload=args.reload,
        factory=True,
        log_level="info",
        app_dir="src",
    )


if __name__ == "__main__":
    main()
