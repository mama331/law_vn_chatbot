from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from vbpl_external_crawler.crawler import VBPLCrawler
from vbpl_external_crawler.settings import load_settings as load_crawler_settings

from ..chunking import LegalMarkdownChunker
from ..config.embedding import load_embedding_settings
from ..embedding import OpenAIEmbedder


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the VBPL ingestion pipeline: crawl, chunk, embed, and upsert."
    )
    parser.add_argument(
        "--crawl-config",
        default="config/vbpl.yaml",
        help="Path to crawler YAML config. Default: config/vbpl.yaml",
    )
    parser.add_argument(
        "--embedding-config",
        default="config/embedding.yaml",
        help="Path to embedding YAML config. Default: config/embedding.yaml",
    )
    parser.add_argument("--crawl-output-dir", help="Override crawler output_dir.")
    parser.add_argument("--embedding-input-dir", help="Override embedding input_dir.")
    parser.add_argument("--embedding-output-dir", help="Override embedding output_dir.")
    parser.add_argument("--limit", type=int, help="Override crawler document limit.")
    parser.add_argument("--collection-name", help="Override Qdrant collection name.")
    parser.add_argument(
        "--target",
        choices=["qdrant", "jsonl", "both"],
        help="Override embedding target.",
    )
    parser.add_argument(
        "--recreate-collection",
        action="store_true",
        help="Drop and recreate the Qdrant collection before upserting.",
    )
    parser.add_argument(
        "--skip-crawl",
        action="store_true",
        help="Only chunk and embed existing Markdown files.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Crawl and chunk only; do not call OpenAI or Qdrant.",
    )
    return parser


def main() -> None:
    load_dotenv()
    args = build_parser().parse_args()

    crawler_settings = load_crawler_settings(Path(args.crawl_config))
    embedding_settings = load_embedding_settings(Path(args.embedding_config))

    if args.crawl_output_dir:
        crawler_settings.output_dir = Path(args.crawl_output_dir)
    if args.limit:
        crawler_settings.limit = args.limit

    if args.embedding_input_dir:
        embedding_settings.input_dir = Path(args.embedding_input_dir)
    elif args.crawl_output_dir:
        embedding_settings.input_dir = Path(args.crawl_output_dir)

    if args.embedding_output_dir:
        embedding_settings.output_dir = Path(args.embedding_output_dir)
    if args.collection_name:
        embedding_settings.qdrant.collection_name = args.collection_name
    if args.target:
        embedding_settings.target = args.target
    if args.recreate_collection:
        embedding_settings.qdrant.recreate_collection = True

    if not args.skip_crawl:
        crawler = VBPLCrawler(crawler_settings)
        report = crawler.run()
        print(
            f"Crawl done. saved={report.saved}, skipped={report.skipped}, "
            f"failed={report.failed}, scanned_pages={report.scanned_pages}"
        )

        if not args.embedding_input_dir:
            embedding_settings.input_dir = crawler_settings.output_dir

    chunker = LegalMarkdownChunker(embedding_settings)
    chunks = chunker.chunk_directory()
    chunks_path = embedding_settings.output_dir / embedding_settings.chunks_file
    chunker.write_chunks(chunks, chunks_path)

    token_total = sum(chunk.token_count for chunk in chunks)
    print(
        f"Chunked {len(chunks)} chunks from {embedding_settings.input_dir} "
        f"({token_total} tokens). Wrote {chunks_path}."
    )

    if args.dry_run:
        return

    embedder = OpenAIEmbedder(embedding_settings)
    if embedding_settings.target in {"jsonl", "both"}:
        embeddings_path = embedding_settings.output_dir / embedding_settings.embeddings_file
        written = embedder.embed_chunks(chunks, embeddings_path)
        print(f"Embedded {written} chunks with {embedding_settings.model}. Wrote {embeddings_path}.")

    if embedding_settings.target in {"qdrant", "both"}:
        written = embedder.embed_to_qdrant(chunks)
        print(
            f"Embedded and upserted {written} chunks with {embedding_settings.model} "
            f"to Qdrant collection {embedding_settings.qdrant.collection_name}."
        )


if __name__ == "__main__":
    main()
