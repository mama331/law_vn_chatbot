from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import tiktoken

from .embedding_settings import EmbeddingSettings
from .text_format import clean_text


SOURCE_RE = re.compile(r"<!--\s*Source_URL:\s*(.*?)\s*-->")
URL_MD5_RE = re.compile(r"<!--\s*URL_MD5:\s*(.*?)\s*-->")
HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
ARTICLE_RE = re.compile(r"^(?:ĐIỀU|DIEU)\s+\d+[\.:]?", re.IGNORECASE)
SECTION_RE = re.compile(r"^(?:CHƯƠNG|CHUONG|PHẦN|PHAN|MỤC|MUC)\s+", re.IGNORECASE)
SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?;:])\s+")


@dataclass
class Chunk:
    chunk_id: str
    source_file: str
    source_url: str
    url_md5: str
    document_title: str
    document_no: str
    section: str
    article: str
    chunk_index: int
    token_count: int
    text_hash: str
    text: str


class LegalMarkdownChunker:
    def __init__(self, settings: EmbeddingSettings) -> None:
        self.settings = settings
        self.encoding = tiktoken.get_encoding("cl100k_base")

    def chunk_directory(self) -> list[Chunk]:
        chunks: list[Chunk] = []
        for path in sorted(self.settings.input_dir.glob("*.md")):
            chunks.extend(self.chunk_file(path))
        return chunks

    def chunk_file(self, path: Path) -> list[Chunk]:
        raw = path.read_text(encoding="utf-8")
        source_url = self._match_or_empty(SOURCE_RE, raw)
        url_md5 = self._match_or_empty(URL_MD5_RE, raw)

        document_title = ""
        current_section = ""
        current_article = ""
        current_heading = ""
        buffer: list[str] = []
        units: list[tuple[str, str, str]] = []

        def flush() -> None:
            nonlocal buffer
            text = clean_text("\n".join(buffer))
            if text:
                units.append((current_section, current_article or current_heading, text))
            buffer = []

        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("<!--"):
                continue

            heading = HEADING_RE.match(line)
            if heading:
                level, heading_text = heading.groups()
                heading_text = clean_text(heading_text)
                if level == "#":
                    document_title = heading_text
                    continue

                if level == "##" or SECTION_RE.match(heading_text):
                    flush()
                    current_section = heading_text
                    current_article = ""
                    current_heading = heading_text
                    continue

                if level == "###" or ARTICLE_RE.match(heading_text):
                    flush()
                    current_article = article_label(heading_text)
                    current_heading = heading_text
                    buffer.append(heading_text)
                    continue

            buffer.append(line)

        flush()

        document_title = document_title or path.stem
        document_no = self._document_no_from_path(path)
        chunks: list[Chunk] = []
        chunk_index = 0

        for section, article, text in units:
            for chunk_text in self._split_text(text):
                if len(chunk_text) < self.settings.min_chunk_chars:
                    continue

                token_count = self.count_tokens(chunk_text)
                text_hash = hashlib.md5(chunk_text.encode("utf-8")).hexdigest()
                chunk_id = hashlib.md5(
                    f"{url_md5}:{path.name}:{chunk_index}:{text_hash}".encode("utf-8")
                ).hexdigest()
                chunks.append(
                    Chunk(
                        chunk_id=chunk_id,
                        source_file=str(path),
                        source_url=source_url,
                        url_md5=url_md5,
                        document_title=document_title,
                        document_no=document_no,
                        section=section,
                        article=article,
                        chunk_index=chunk_index,
                        token_count=token_count,
                        text_hash=text_hash,
                        text=chunk_text,
                    )
                )
                chunk_index += 1

        return chunks

    def write_chunks(self, chunks: Iterable[Chunk], path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as file:
            for chunk in chunks:
                file.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")

    def count_tokens(self, text: str) -> int:
        return len(self.encoding.encode(text))

    def _split_text(self, text: str) -> list[str]:
        if self.count_tokens(text) <= self.settings.max_tokens:
            return [text]

        paragraphs = [clean_text(part) for part in text.split("\n") if clean_text(part)]
        if len(paragraphs) <= 1:
            paragraphs = self._sentence_chunks(text)

        chunks: list[str] = []
        current: list[str] = []
        current_tokens = 0

        for paragraph in paragraphs:
            paragraph_tokens = self.count_tokens(paragraph)
            if paragraph_tokens > self.settings.max_tokens:
                for piece in self._token_windows(paragraph):
                    chunks.append(piece)
                continue

            if current and current_tokens + paragraph_tokens > self.settings.max_tokens:
                chunks.append(clean_text("\n".join(current)))
                current = self._overlap_tail(current)
                current_tokens = self.count_tokens("\n".join(current)) if current else 0

            current.append(paragraph)
            current_tokens += paragraph_tokens

        if current:
            chunks.append(clean_text("\n".join(current)))

        return chunks

    def _sentence_chunks(self, text: str) -> list[str]:
        sentences = [clean_text(sentence) for sentence in SENTENCE_BOUNDARY_RE.split(text)]
        return [sentence for sentence in sentences if sentence]

    def _token_windows(self, text: str) -> list[str]:
        tokens = self.encoding.encode(text)
        step = max(1, self.settings.max_tokens - self.settings.overlap_tokens)
        windows: list[str] = []
        for start in range(0, len(tokens), step):
            window = tokens[start : start + self.settings.max_tokens]
            if not window:
                continue
            windows.append(clean_text(self.encoding.decode(window)))
            if start + self.settings.max_tokens >= len(tokens):
                break
        return windows

    def _overlap_tail(self, paragraphs: list[str]) -> list[str]:
        if self.settings.overlap_tokens <= 0:
            return []

        kept: list[str] = []
        total = 0
        for paragraph in reversed(paragraphs):
            tokens = self.count_tokens(paragraph)
            if kept and total + tokens > self.settings.overlap_tokens:
                break
            kept.append(paragraph)
            total += tokens
        return list(reversed(kept))

    def _match_or_empty(self, pattern: re.Pattern[str], text: str) -> str:
        match = pattern.search(text)
        return clean_text(match.group(1)) if match else ""

    def _document_no_from_path(self, path: Path) -> str:
        return path.stem.replace("-", " ")


def article_label(text: str) -> str:
    text = clean_text(text)
    if len(text) <= 260:
        return text

    split_match = re.search(r"\s+(?=\d+\.\s)", text)
    if split_match and split_match.start() >= 12:
        return text[: split_match.start()].strip()

    sentence_match = re.search(r"(?<=[.!?;:])\s+", text)
    if sentence_match and sentence_match.start() >= 12:
        return text[: sentence_match.start()].strip()

    return text[:260].rstrip(" ,;:") + "..."
