from __future__ import annotations

import argparse
import textwrap
from pathlib import Path

from dotenv import load_dotenv

from .retrieval_settings import load_retrieval_settings
from .retriever import QdrantRetriever


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Search VBPL chunks in Qdrant.")
    parser.add_argument("query", help="User query to retrieve legal chunks for.")
    parser.add_argument(
        "--config",
        default="config/retrieval.yaml",
        help="Path to retrieval YAML config. Default: config/retrieval.yaml",
    )
    parser.add_argument("--top-k", type=int, help="Number of results to print.")
    parser.add_argument("--no-hybrid", action="store_true", help="Disable local keyword boost.")
    parser.add_argument("--no-dedupe", action="store_true", help="Allow multiple chunks from the same article.")
    parser.add_argument("--collection-name", help="Override Qdrant collection name.")
    return parser


def main() -> None:
    load_dotenv()
    args = build_parser().parse_args()
    settings = load_retrieval_settings(Path(args.config))

    if args.top_k:
        settings.top_k = args.top_k
    if args.no_hybrid:
        settings.hybrid = False
    if args.no_dedupe:
        settings.dedupe = False
    if args.collection_name:
        settings.qdrant.collection_name = args.collection_name

    results = QdrantRetriever(settings).search(args.query, top_k=settings.top_k)
    for index, result in enumerate(results, start=1):
        payload = result.payload
        print(
            f"\n[{index}] score={result.score:.4f} "
            f"vector={result.vector_score:.4f} keyword={result.keyword_score:.4f}"
        )
        print(f"document: {payload.get('document_title', '')}")
        section = payload.get("section") or ""
        article = payload.get("article") or ""
        if section or article:
            print(f"location: {section} {article}".strip())
        print(f"url: {payload.get('source_url', '')}")
        excerpt = textwrap.shorten(str(payload.get("text", "")), width=700, placeholder="...")
        print(f"excerpt: {excerpt}")


if __name__ == "__main__":
    main()
