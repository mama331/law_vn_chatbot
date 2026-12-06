from pathlib import Path

from be_chatbot_core.config.embedding import load_embedding_settings
from be_chatbot_core.config.retrieval import load_retrieval_settings
from be_chatbot_core.config.rag import load_rag_settings


def test_local_models_override_both_indexing_and_queries(monkeypatch):
    monkeypatch.setenv("AI_EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("AI_EMBEDDING_DIMENSIONS", "1024")
    monkeypatch.setenv("AI_ANSWER_MODEL", "qwen2.5:7b")
    indexing = load_embedding_settings(Path("config/embedding_doanh_nghiep.yaml"))
    retrieval = load_retrieval_settings(Path("config/retrieval.yaml"))
    rag = load_rag_settings(Path("config/rag.yaml"))
    assert indexing.model == retrieval.model == "bge-m3"
    assert indexing.dimensions == retrieval.dimensions == 1024
    assert rag.answer_model == "qwen2.5:7b"
