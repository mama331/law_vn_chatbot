from __future__ import annotations

import re
import unicodedata


INVALID_FILENAME_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
WHITESPACE = re.compile(r"\s+")
LEGAL_BOUNDARY = re.compile(
    r"\s+(?=(?:PHẦN|PHAN|CHƯƠNG|CHUONG|MỤC|MUC|ĐIỀU|DIEU)\s+[IVXLCDM0-9]+[\.:])",
    re.IGNORECASE,
)


def clean_text(value: str) -> str:
    value = value.replace("\xa0", " ")
    value = WHITESPACE.sub(" ", value)
    return value.strip()


def filename_from_document_no(document_no: str) -> str:
    normalized = unicodedata.normalize("NFKD", document_no)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_text = ascii_text.replace("/", "-").replace(" ", "-")
    ascii_text = INVALID_FILENAME_CHARS.sub("-", ascii_text)
    ascii_text = re.sub(r"-+", "-", ascii_text).strip("-")
    return f"{ascii_text or 'van-ban'}.md"


def title_from_parts(document_no: str, summary: str) -> str:
    title = clean_text(" ".join(part for part in [document_no, summary] if part))
    return title or "Văn bản pháp luật"


def paragraphs_to_markdown(title: str, paragraphs: list[str]) -> str:
    lines = [f"# {title}", ""]
    seen_title = False

    for paragraph in paragraphs:
        text = clean_text(paragraph)
        if not text:
            continue
        if not seen_title and text.lower() == title.lower():
            seen_title = True
            continue

        heading = heading_prefix(text)
        if heading:
            lines.append(f"{heading} {text}")
        else:
            lines.append(text)
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def legal_text_to_paragraphs(text: str) -> list[str]:
    text = clean_text(text)
    if not text:
        return []

    chunks = LEGAL_BOUNDARY.split(text)
    paragraphs: list[str] = []
    for chunk in chunks:
        chunk = clean_text(chunk)
        if not chunk:
            continue
        paragraphs.append(chunk)
    return paragraphs


def heading_prefix(text: str) -> str | None:
    upper = text.upper()
    if re.match(r"^(PHẦN|PHAN)\s+[IVXLCDM0-9]+", upper):
        return "##"
    if re.match(r"^(CHƯƠNG|CHUONG)\s+[IVXLCDM0-9]+", upper):
        return "##"
    if re.match(r"^(MỤC|MUC)\s+[IVXLCDM0-9]+", upper):
        return "###"
    if re.match(r"^(ĐIỀU|DIEU)\s+\d+[\.:]", upper):
        return "###"
    return None
