from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from .rag import VBPLRAG
from .rag_settings import load_rag_settings
from .retrieval_settings import load_retrieval_settings
from .retriever import QdrantRetriever


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ask a legal question using VBPL RAG.")
    parser.add_argument("question", help="Legal question to answer.")
    parser.add_argument(
        "--config",
        default="config/rag.yaml",
        help="Path to RAG YAML config. Default: config/rag.yaml",
    )
    parser.add_argument("--model", help="Override answer model from config.")
    parser.add_argument("--top-k", type=int, help="Override top_k from config.")
    parser.add_argument("--show-sources", action="store_true", help="Print retrieved sources after the answer.")
    return parser


def main() -> None:
    load_dotenv()
    args = build_parser().parse_args()
    rag_settings = load_rag_settings(Path(args.config))

    if args.model:
        rag_settings.answer_model = args.model
    if args.top_k:
        rag_settings.top_k = args.top_k

    retrieval_settings = load_retrieval_settings(rag_settings.retrieval_config)
    retrieval_settings.top_k = rag_settings.top_k

    answer = VBPLRAG(rag_settings, QdrantRetriever(retrieval_settings)).ask(args.question)
    print(answer.answer)

    if args.show_sources:
        print("\n--- Retrieved sources ---")
        for source in answer.sources:
            location = " | ".join(part for part in [source.section, source.article] if part)
            print(f"[{source.index}] score={source.score:.4f}")
            print(f"document: {source.document_title}")
            if location:
                print(f"location: {location}")
            print(f"url: {source.source_url}")


if __name__ == "__main__":
    main()
