from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from .langgraph_rag import LangGraphRAG
from .langgraph_settings import load_langgraph_settings
from .rag_settings import load_rag_settings
from .retrieval_settings import load_retrieval_settings
from .retriever import QdrantRetriever


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ask a legal question through a LangGraph RAG workflow.")
    parser.add_argument("question", help="Legal question to answer.")
    parser.add_argument(
        "--config",
        default="config/langgraph.yaml",
        help="Path to LangGraph YAML config. Default: config/langgraph.yaml",
    )
    parser.add_argument("--trace", action="store_true", help="Print graph node updates as they run.")
    parser.add_argument("--show-sources", action="store_true", help="Print retrieved sources after the answer.")
    return parser


def main() -> None:
    load_dotenv(".env")
    args = build_parser().parse_args()
    graph_settings = load_langgraph_settings(Path(args.config))
    rag_settings = load_rag_settings(graph_settings.rag_config)
    retrieval_settings = load_retrieval_settings(rag_settings.retrieval_config)
    retrieval_settings.top_k = rag_settings.top_k

    graph = LangGraphRAG(
        graph_settings=graph_settings,
        rag_settings=rag_settings,
        retriever=QdrantRetriever(retrieval_settings),
    )
    answer = graph.ask(args.question, include_trace=args.trace)

    if not args.trace:
        print(answer.answer)

    if args.show_sources:
        print("\n--- Sources ---")
        for source in answer.sources:
            location = " | ".join(part for part in [source.section, source.article] if part)
            print(f"[{source.index}] score={source.score:.4f}")
            print(f"document: {source.document_title}")
            if location:
                print(f"location: {location}")
            print(f"url: {source.source_url}")


if __name__ == "__main__":
    main()
