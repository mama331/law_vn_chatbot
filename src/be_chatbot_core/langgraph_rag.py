from __future__ import annotations

from dataclasses import asdict
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from .langgraph_settings import LangGraphSettings
from .rag import RAGAnswer, Source, VBPLRAG
from .rag_settings import RAGSettings
from .retriever import QdrantRetriever, SearchResult


class LegalRAGState(TypedDict, total=False):
    question: str
    original_question: str
    active_query: str
    attempt_count: int
    rewrites: list[str]
    results: list[SearchResult]
    enough_context: bool
    answer: str
    sources: list[Source]
    trace: list[str]


class LangGraphRAG:
    """Small LangGraph workflow for learning deterministic RAG orchestration."""

    def __init__(
        self,
        graph_settings: LangGraphSettings,
        rag_settings: RAGSettings,
        retriever: QdrantRetriever,
    ) -> None:
        self.graph_settings = graph_settings
        self.rag_settings = rag_settings
        self.retriever = retriever
        self.rag = VBPLRAG(rag_settings, retriever)
        self.app = self._build_graph()

    def ask(self, question: str, include_trace: bool = False) -> RAGAnswer:
        initial_state: LegalRAGState = {
            "question": question,
            "original_question": question,
            "active_query": question,
            "attempt_count": 1,
            "rewrites": [],
            "trace": [],
        }

        if include_trace:
            final_state: LegalRAGState | None = None
            for update in self.app.stream(initial_state):
                node_name, node_update = next(iter(update.items()))
                print_trace_step(node_name, node_update)
                final_state = {**(final_state or initial_state), **node_update}
            state = final_state or initial_state
        else:
            state = self.app.invoke(initial_state)

        return RAGAnswer(
            answer=state.get("answer", ""),
            sources=state.get("sources", []),
        )

    def _build_graph(self):
        graph = StateGraph(LegalRAGState)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("grade_context", self._grade_context)
        graph.add_node("rewrite_query", self._rewrite_query)
        graph.add_node("answer", self._answer)
        graph.add_node("insufficient_context", self._insufficient_context)

        graph.add_edge(START, "retrieve")
        graph.add_edge("retrieve", "grade_context")
        graph.add_conditional_edges(
            "grade_context",
            self._route_after_grading,
            {
                "answer": "answer",
                "rewrite_query": "rewrite_query",
                "insufficient_context": "insufficient_context",
            },
        )
        graph.add_edge("rewrite_query", "retrieve")
        graph.add_edge("answer", END)
        graph.add_edge("insufficient_context", END)
        return graph.compile()

    def _retrieve(self, state: LegalRAGState) -> LegalRAGState:
        active_query = state.get("active_query") or state["question"]
        results = self.retriever.search(active_query, top_k=self.rag_settings.top_k)
        return {
            "results": results,
            "trace": [
                *state.get("trace", []),
                f"retrieve attempt={state.get('attempt_count', 1)}: {len(results)} chunks",
            ],
        }

    def _grade_context(self, state: LegalRAGState) -> LegalRAGState:
        results = state.get("results", [])
        best_score = max((result.score for result in results), default=0.0)
        enough_context = (
            len(results) >= self.graph_settings.min_sources
            and best_score >= self.graph_settings.min_best_score
        )
        return {
            "enough_context": enough_context,
            "trace": [
                *state.get("trace", []),
                f"grade_context: enough={enough_context}, best_score={best_score:.4f}",
            ],
        }

    def _route_after_grading(
        self,
        state: LegalRAGState,
    ) -> Literal["answer", "rewrite_query", "insufficient_context"]:
        if state.get("enough_context"):
            return "answer"
        if state.get("attempt_count", 1) < self.graph_settings.max_attempts:
            return "rewrite_query"
        return "insufficient_context"

    def _rewrite_query(self, state: LegalRAGState) -> LegalRAGState:
        original_question = state.get("original_question") or state["question"]
        active_query = state.get("active_query") or original_question
        rewrites = state.get("rewrites", [])
        attempt_count = state.get("attempt_count", 1) + 1

        prompt = (
            "Bạn đang viết lại truy vấn tìm kiếm cho hệ thống RAG pháp luật Việt Nam.\n"
            "Mục tiêu: tạo một truy vấn ngắn, giàu từ khóa pháp lý, giúp tìm đúng văn bản/điều khoản.\n"
            "Không trả lời câu hỏi. Không thêm thông tin không có trong câu hỏi.\n\n"
            f"Câu hỏi gốc: {original_question}\n"
            f"Truy vấn vừa dùng: {active_query}\n"
            f"Các truy vấn đã rewrite: {rewrites or 'chưa có'}\n\n"
            "Chỉ trả về một dòng truy vấn mới."
        )
        response = self.rag.client.responses.create(
            model=self.rag_settings.answer_model,
            instructions="Bạn là bộ viết lại truy vấn tìm kiếm pháp luật. Chỉ trả về truy vấn.",
            input=prompt,
            temperature=0.0,
            max_output_tokens=120,
        )
        rewritten_query = response.output_text.strip().strip('"')
        if not rewritten_query:
            rewritten_query = original_question

        return {
            "active_query": rewritten_query,
            "attempt_count": attempt_count,
            "rewrites": [*rewrites, rewritten_query],
            "trace": [
                *state.get("trace", []),
                f"rewrite_query attempt={attempt_count}: {rewritten_query}",
            ],
        }

    def _answer(self, state: LegalRAGState) -> LegalRAGState:
        results = state.get("results", [])
        context, sources = self.rag._build_context(results)
        prompt = self.rag._build_prompt(state.get("original_question") or state["question"], context)
        response = self.rag.client.responses.create(
            model=self.rag_settings.answer_model,
            instructions=self.rag_settings.system_prompt,
            input=prompt,
            temperature=self.rag_settings.temperature,
            max_output_tokens=self.rag_settings.max_output_tokens,
        )
        return {
            "answer": response.output_text.strip(),
            "sources": sources,
            "trace": [*state.get("trace", []), f"answer: {len(sources)} sources"],
        }

    def _insufficient_context(self, state: LegalRAGState) -> LegalRAGState:
        return {
            "answer": (
                "Chưa tìm thấy căn cứ trực tiếp trong dữ liệu hiện có để trả lời câu hỏi này."
            ),
            "sources": [],
            "trace": [*state.get("trace", []), "insufficient_context"],
        }


def print_trace_step(node_name: str, node_update: dict) -> None:
    print(f"\n[{node_name}]")
    if "active_query" in node_update:
        print(f"active_query={node_update['active_query']}")
    if "attempt_count" in node_update:
        print(f"attempt_count={node_update['attempt_count']}")
    if "results" in node_update:
        print(f"retrieved_chunks={len(node_update['results'])}")
        for index, result in enumerate(node_update["results"][:3], start=1):
            payload = result.payload
            print(
                f"  {index}. score={result.score:.4f} "
                f"doc={payload.get('document_title', '')}"
            )
    if "enough_context" in node_update:
        print(f"enough_context={node_update['enough_context']}")
    if "answer" in node_update:
        print(node_update["answer"][:800])
    if "sources" in node_update:
        compact_sources = [
            {
                "index": source.index,
                "score": round(source.score, 4),
                "document_title": source.document_title,
                "article": source.article,
            }
            for source in node_update["sources"]
        ]
        print(f"sources={compact_sources}")
