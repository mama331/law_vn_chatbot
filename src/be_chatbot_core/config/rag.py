from __future__ import annotations

import os

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


DEFAULT_SYSTEM_PROMPT = """Bạn là trợ lý pháp luật Việt Nam. Chỉ trả lời dựa trên NGUỒN được cung cấp.
Nếu nguồn không đủ để trả lời chắc chắn, hãy nói rõ chưa tìm thấy căn cứ trong dữ liệu hiện có.
Nếu câu hỏi chứa số hiệu, năm, địa danh, đối tượng hoặc tình huống không xuất hiện rõ trong nguồn,
không được suy luận phủ định toàn bộ; hãy nói chưa tìm thấy căn cứ trực tiếp trong dữ liệu hiện có.
Không tự bịa số điều, số khoản, ngày hiệu lực hoặc nghĩa vụ pháp lý.
Trả lời bằng tiếng Việt, ngắn gọn, có cấu trúc.
Với mỗi ý pháp lý quan trọng, trích dẫn nguồn bằng ký hiệu [1], [2] tương ứng với danh sách nguồn."""


@dataclass
class RAGSettings:
    retrieval_config: Path = Path("config/retrieval.yaml")
    answer_model: str = "gpt-4.1-mini"
    temperature: float = 0.1
    max_output_tokens: int = 1200
    max_context_tokens: int = 7000
    max_memory_tokens: int = 1200
    top_k: int = 6
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    answer_template: str = "Câu trả lời:\n...\n\nCăn cứ:\n- ...\n\nNguồn:\n[1] ..."


def load_rag_settings(path: Path) -> RAGSettings:
    with path.open("r", encoding="utf-8") as file:
        raw: dict[str, Any] = yaml.safe_load(file) or {}

    return RAGSettings(
        retrieval_config=Path(raw.get("retrieval_config", RAGSettings.retrieval_config)),
        answer_model=os.environ.get("AI_ANSWER_MODEL") or str(raw.get("answer_model", RAGSettings.answer_model)),
        temperature=float(raw.get("temperature", RAGSettings.temperature)),
        max_output_tokens=int(raw.get("max_output_tokens", RAGSettings.max_output_tokens)),
        max_context_tokens=int(raw.get("max_context_tokens", RAGSettings.max_context_tokens)),
        max_memory_tokens=int(raw.get("max_memory_tokens", RAGSettings.max_memory_tokens)),
        top_k=int(raw.get("top_k", RAGSettings.top_k)),
        system_prompt=str(raw.get("system_prompt", RAGSettings.system_prompt)),
        answer_template=str(raw.get("answer_template", RAGSettings.answer_template)),
    )
