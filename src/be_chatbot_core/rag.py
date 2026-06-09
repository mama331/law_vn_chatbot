from __future__ import annotations

import logging
from dataclasses import dataclass
from collections.abc import Iterator
from time import perf_counter

import tiktoken
from openai import OpenAI

from .conversation_memory import ConversationTurn
from .config.rag import RAGSettings
from .retriever import QdrantRetriever, SearchResult


logger = logging.getLogger("uvicorn.error")


@dataclass
class Source:
    index: int
    score: float
    document_title: str
    article: str
    section: str
    source_url: str
    chunk_id: str


@dataclass
class RAGAnswer:
    answer: str
    sources: list[Source]


@dataclass
class PreparedRAGAnswer:
    prompt: str
    sources: list[Source]
    started: float
    retrieval_ms: float
    context_ms: float


class VBPLRAG:
    def __init__(self, settings: RAGSettings, retriever: QdrantRetriever) -> None:
        self.settings = settings
        self.retriever = retriever
        self.client = OpenAI()
        self.encoding = tiktoken.get_encoding("cl100k_base")

    def ask(
        self,
        question: str,
        top_k: int | None = None,
        conversation: list[ConversationTurn] | None = None,
    ) -> RAGAnswer:
        prepared = self.prepare_answer(question, top_k=top_k, conversation=conversation)
        answer_started = perf_counter()
        response = self.client.responses.create(
            model=self.settings.answer_model,
            instructions=self.settings.system_prompt,
            input=prepared.prompt,
            temperature=self.settings.temperature,
            max_output_tokens=self.settings.max_output_tokens,
        )
        answer_ms = elapsed_ms(answer_started)
        logger.info(
            "event=rag_latency total_ms=%.2f retrieval_ms=%.2f context_ms=%.2f "
            "answer_ms=%.2f source_count=%d",
            elapsed_ms(prepared.started),
            prepared.retrieval_ms,
            prepared.context_ms,
            answer_ms,
            len(prepared.sources),
        )
        return RAGAnswer(answer=response.output_text.strip(), sources=prepared.sources)

    def prepare_answer(
        self,
        question: str,
        top_k: int | None = None,
        conversation: list[ConversationTurn] | None = None,
    ) -> PreparedRAGAnswer:
        total_started = perf_counter()
        retrieval_started = perf_counter()
        retrieval_query = self._build_retrieval_query(question, conversation or [])
        results = self.retriever.search(retrieval_query, top_k=top_k or self.settings.top_k)
        retrieval_ms = elapsed_ms(retrieval_started)

        context_started = perf_counter()
        context, sources = self._build_context(results)
        prompt = self._build_prompt(question, context, conversation=conversation)
        context_ms = elapsed_ms(context_started)

        return PreparedRAGAnswer(
            prompt=prompt,
            sources=sources,
            started=total_started,
            retrieval_ms=retrieval_ms,
            context_ms=context_ms,
        )

    def stream_prepared_answer(self, prepared: PreparedRAGAnswer) -> Iterator[str]:
        answer_started = perf_counter()
        with self.client.responses.stream(
            model=self.settings.answer_model,
            instructions=self.settings.system_prompt,
            input=prepared.prompt,
            temperature=self.settings.temperature,
            max_output_tokens=self.settings.max_output_tokens,
        ) as stream:
            for event in stream:
                if getattr(event, "type", "") == "response.output_text.delta":
                    delta = str(getattr(event, "delta", ""))
                    if delta:
                        yield delta

        logger.info(
            "event=rag_stream_latency total_ms=%.2f retrieval_ms=%.2f context_ms=%.2f "
            "answer_ms=%.2f source_count=%d",
            elapsed_ms(prepared.started),
            prepared.retrieval_ms,
            prepared.context_ms,
            elapsed_ms(answer_started),
            len(prepared.sources),
        )

    def _build_retrieval_query(
        self,
        question: str,
        conversation: list[ConversationTurn],
    ) -> str:
        if not conversation:
            return question
        return f"{conversation[-1].question}\n{question}"

    def _build_context(self, results: list[SearchResult]) -> tuple[str, list[Source]]:
        blocks: list[str] = []
        sources: list[Source] = []
        token_budget = self.settings.max_context_tokens
        used_tokens = 0

        for source_index, result in enumerate(results, start=1):
            payload = result.payload
            source = Source(
                index=source_index,
                score=result.score,
                document_title=str(payload.get("document_title", "")),
                article=str(payload.get("article", "")),
                section=str(payload.get("section", "")),
                source_url=str(payload.get("source_url", "")),
                chunk_id=str(payload.get("chunk_id", "")),
            )
            block = self._source_block(source, str(payload.get("text", "")))
            block_tokens = len(self.encoding.encode(block))

            if used_tokens + block_tokens > token_budget:
                remaining = token_budget - used_tokens
                if remaining < 200:
                    break
                block = self._trim_to_tokens(block, remaining)
                block_tokens = len(self.encoding.encode(block))

            blocks.append(block)
            sources.append(source)
            used_tokens += block_tokens

        return "\n\n".join(blocks), sources

    def _source_block(self, source: Source, text: str) -> str:
        location_parts = [part for part in [source.section, source.article] if part]
        location = " | ".join(location_parts) if location_parts else "Không rõ vị trí"
        return (
            f"[{source.index}]\n"
            f"Văn bản: {source.document_title}\n"
            f"Vị trí: {location}\n"
            f"URL: {source.source_url}\n"
            f"Nội dung:\n{text}"
        )

    def _build_prompt(
        self,
        question: str,
        context: str,
        conversation: list[ConversationTurn] | None = None,
    ) -> str:
        conversation_text = self._format_conversation(conversation or [])
        return (
            f"LỊCH SỬ HỘI THOẠI GẦN ĐÂY:\n{conversation_text}\n\n"
            f"CÂU HỎI:\n{question}\n\n"
            f"NGUỒN:\n{context or 'Không có nguồn phù hợp.'}\n\n"
            "QUY TẮC KIỂM TRA CĂN CỨ:\n"
            "- Nếu câu hỏi hỏi một tình huống/số hiệu/năm/địa danh cụ thể nhưng nguồn không nhắc trực tiếp đến chi tiết đó, "
            "hãy trả lời rằng chưa tìm thấy căn cứ trực tiếp trong dữ liệu hiện có.\n"
            "- Không kết luận 'không quy định' chỉ vì nguồn được truy xuất không đề cập đến nội dung đó.\n\n"
            f"YÊU CẦU ĐỊNH DẠNG:\n{self.settings.answer_template}\n"
        )

    def _format_conversation(self, conversation: list[ConversationTurn]) -> str:
        if not conversation:
            return "Không có."
        blocks = [
            f"Lượt {index}:\nNgười dùng: {turn.question}\nTrợ lý: {turn.answer}"
            for index, turn in enumerate(conversation, start=1)
        ]
        text = "\n\n".join(blocks)
        return self._trim_to_tokens(text, self.settings.max_memory_tokens)

    def _trim_to_tokens(self, text: str, max_tokens: int) -> str:
        tokens = self.encoding.encode(text)
        if len(tokens) <= max_tokens:
            return text
        return self.encoding.decode(tokens[:max_tokens]).rstrip() + "\n...[đã rút gọn]"


def elapsed_ms(started: float) -> float:
    return (perf_counter() - started) * 1000
