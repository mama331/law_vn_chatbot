from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from ..chunking import LegalMarkdownChunker
from ..config.embedding import load_embedding_settings
from ..embedding import OpenAIEmbedder


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Chunk crawled VBPL Markdown files and embed with OpenAI."
    )
    parser.add_argument(
        "--config",
        default="config/embedding.yaml",
        help="Path to YAML embedding config. Default: config/embedding.yaml",
    )
    parser.add_argument("--input-dir", help="Override input_dir from config.")
    parser.add_argument("--output-dir", help="Override output_dir from config.")
    parser.add_argument("--model", help="Override embedding model from config.")
    parser.add_argument("--dimensions", type=int, help="Override dimensions from config.")
    parser.add_argument(
        "--target",
        choices=["qdrant", "jsonl", "both"],
        help="Override target from config.",
    )
    parser.add_argument("--collection-name", help="Override Qdrant collection name from config.")
    parser.add_argument("--recreate-collection", action="store_true", help="Drop and recreate Qdrant collection.")
    parser.add_argument("--dry-run", action="store_true", help="Only chunk and report stats; do not call OpenAI.")
    return parser


def main() -> None:
    load_dotenv()
    args = build_parser().parse_args()
    settings = load_embedding_settings(Path(args.config))

    if args.input_dir:
        settings.input_dir = Path(args.input_dir)
    if args.output_dir:
        settings.output_dir = Path(args.output_dir)
    if args.model:
        settings.model = args.model
    if args.dimensions:
        settings.dimensions = args.dimensions
    if args.target:
        settings.target = args.target
    if args.collection_name:
        settings.qdrant.collection_name = args.collection_name
    if args.recreate_collection:
        settings.qdrant.recreate_collection = True

    chunker = LegalMarkdownChunker(settings)
    chunks = chunker.chunk_directory()
    chunks_path = settings.output_dir / settings.chunks_file
    chunker.write_chunks(chunks, chunks_path)

    token_total = sum(chunk.token_count for chunk in chunks)
    print(
        f"Chunked {len(chunks)} chunks from {settings.input_dir} "
        f"({token_total} tokens). Wrote {chunks_path}."
    )

    if args.dry_run:
        return

    embedder = OpenAIEmbedder(settings)
    if settings.target in {"jsonl", "both"}:
        embeddings_path = settings.output_dir / settings.embeddings_file
        written = embedder.embed_chunks(chunks, embeddings_path)
        print(f"Embedded {written} chunks with {settings.model}. Wrote {embeddings_path}.")

    if settings.target in {"qdrant", "both"}:
        written = embedder.embed_to_qdrant(chunks)
        print(
            f"Embedded and upserted {written} chunks with {settings.model} "
            f"to Qdrant collection {settings.qdrant.collection_name}."
        )


if __name__ == "__main__":
    main()
