from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from bs4 import BeautifulSoup
from docx import Document
from pypdf import PdfReader

from .text_format import clean_text


SUPPORTED_ATTACHMENT_EXTENSIONS = {".docx", ".doc", ".pdf", ".html", ".htm", ".txt"}


def extract_attachment_text(content: bytes, url: str) -> list[str]:
    suffix = Path(url.split("?", 1)[0]).suffix.lower()
    if suffix == ".docx":
        return extract_docx_text(content)
    if suffix == ".pdf":
        return extract_pdf_text(content)
    if suffix == ".doc":
        return extract_doc_text(content)
    if suffix in {".html", ".htm"}:
        return extract_html_text(content)
    if suffix == ".txt":
        return extract_plain_text(content)
    return []


def extract_docx_text(content: bytes) -> list[str]:
    document = Document(io.BytesIO(content))
    paragraphs: list[str] = []

    for paragraph in document.paragraphs:
        text = clean_text(paragraph.text)
        if text:
            paragraphs.append(text)

    for table in document.tables:
        for row in table.rows:
            row_text = " | ".join(clean_text(cell.text) for cell in row.cells if clean_text(cell.text))
            if row_text:
                paragraphs.append(row_text)

    return paragraphs


def extract_pdf_text(content: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(content))
    paragraphs: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        for line in text.splitlines():
            line = clean_text(line)
            if line:
                paragraphs.append(line)
    return paragraphs


def extract_doc_text(content: bytes) -> list[str]:
    # Older .doc files need an external converter. If antiword is installed,
    # use it; otherwise the crawler will fall back to page metadata.
    if not shutil.which("antiword"):
        return []

    with tempfile.NamedTemporaryFile(suffix=".doc") as tmp:
        tmp.write(content)
        tmp.flush()
        result = subprocess.run(
            ["antiword", tmp.name],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    if result.returncode != 0:
        return []
    return extract_plain_text(result.stdout.encode("utf-8"))


def extract_html_text(content: bytes) -> list[str]:
    soup = BeautifulSoup(content, "lxml")
    for element in soup(["script", "style", "noscript"]):
        element.decompose()
    return [clean_text(text) for text in soup.stripped_strings if clean_text(text)]


def extract_plain_text(content: bytes) -> list[str]:
    for encoding in ("utf-8", "utf-16", "cp1258", "latin-1"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = content.decode("utf-8", errors="ignore")
    return [clean_text(line) for line in text.splitlines() if clean_text(line)]
