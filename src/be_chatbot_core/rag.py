from __future__ import annotations

from dataclasses import dataclass

import tiktoken
from openai import OpenAI

from .rag_settings import RAGSettings
from .retriever import QdrantRetriever, SearchResult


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


class VBPLRAG:
    def __init__(self, settings: RAGSettings, retriever: QdrantRetriever) -> None:
        self.settings = settings
        self.retriever = retriever
        self.client = OpenAI()
        self.encoding = tiktoken.get_encoding("cl100k_base")

    def ask(self, question: str, top_k: int | None = None) -> RAGAnswer:
        results = self.retriever.search(question, top_k=top_k or self.settings.top_k)
        context, sources = self._build_context(results)
        prompt = self._build_prompt(question, context)

        response = self.client.responses.create(
            model=self.settings.answer_model,
            instructions=self.settings.system_prompt,
            input=prompt,
            temperature=self.settings.temperature,
            max_output_tokens=self.settings.max_output_tokens,
        )
        return RAGAnswer(answer=response.output_text.strip(), sources=sources)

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

    def _build_prompt(self, question: str, context: str) -> str:
        return (
            f"CÂU HỎI:\n{question}\n\n"
            f"NGUỒN:\n{context or 'Không có nguồn phù hợp.'}\n\n"
            "QUY TẮC KIỂM TRA CĂN CỨ:\n"
            "- Nếu câu hỏi hỏi một tình huống/số hiệu/năm/địa danh cụ thể nhưng nguồn không nhắc trực tiếp đến chi tiết đó, "
            "hãy trả lời rằng chưa tìm thấy căn cứ trực tiếp trong dữ liệu hiện có.\n"
            "- Không kết luận 'không quy định' chỉ vì nguồn được truy xuất không đề cập đến nội dung đó.\n\n"
            f"YÊU CẦU ĐỊNH DẠNG:\n{self.settings.answer_template}\n"
        )

    def _trim_to_tokens(self, text: str, max_tokens: int) -> str:
        tokens = self.encoding.encode(text)
        if len(tokens) <= max_tokens:
            return text
        return self.encoding.decode(tokens[:max_tokens]).rstrip() + "\n...[đã rút gọn]"
