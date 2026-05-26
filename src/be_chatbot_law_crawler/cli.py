from __future__ import annotations

import argparse
from pathlib import Path

from .crawler import VBPLCrawler
from .settings import load_settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Crawl legal documents from vbpl.vn and save them as Markdown."
    )
    parser.add_argument(
        "--config",
        default="config/vbpl.yaml",
        help="Path to YAML config file. Default: config/vbpl.yaml",
    )
    parser.add_argument(
        "--output-dir",
        help="Override output_dir from config.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Override document limit from config.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    settings = load_settings(Path(args.config))

    if args.output_dir:
        settings.output_dir = Path(args.output_dir)
    if args.limit:
        settings.limit = args.limit

    crawler = VBPLCrawler(settings)
    report = crawler.run()
    print(
        f"Done. saved={report.saved}, skipped={report.skipped}, "
        f"failed={report.failed}, scanned_pages={report.scanned_pages}"
    )


if __name__ == "__main__":
    main()
