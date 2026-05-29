from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SavedDocument:
    document_no: str
    source_url: str
    url_md5: str
    file_path: str


class CrawlState:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.state_dir / "downloaded.jsonl"
        self.csv_path = self.state_dir / "downloaded.csv"
        self.document_numbers: set[str] = set()
        self.url_hashes: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.jsonl_path.exists():
            return
        with self.jsonl_path.open("r", encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                item = json.loads(line)
                self.document_numbers.add(item["document_no"])
                self.url_hashes.add(item["url_md5"])

    def contains(self, document_no: str, url_md5: str) -> bool:
        return document_no in self.document_numbers or url_md5 in self.url_hashes

    def add(self, document: SavedDocument) -> None:
        self.document_numbers.add(document.document_no)
        self.url_hashes.add(document.url_md5)
        with self.jsonl_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(document.__dict__, ensure_ascii=False) + "\n")
        self._write_csv()

    def _write_csv(self) -> None:
        rows: list[dict[str, str]] = []
        if self.jsonl_path.exists():
            with self.jsonl_path.open("r", encoding="utf-8") as file:
                rows = [json.loads(line) for line in file if line.strip()]
        with self.csv_path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=["document_no", "source_url", "url_md5", "file_path"],
            )
            writer.writeheader()
            writer.writerows(rows)
