from __future__ import annotations

from ..ask_cache import QdrantSemanticAskCache, RedisAskCache
from ..config.rag import RAGSettings
from ..config.retrieval import load_retrieval_settings
from ..conversation_memory import RedisConversationMemory
from ..rag import VBPLRAG
from ..retriever import QdrantRetriever


class AppContainer:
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
