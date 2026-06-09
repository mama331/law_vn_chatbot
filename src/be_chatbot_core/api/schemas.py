from __future__ import annotations

from pydantic import BaseModel, Field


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
