from __future__ import annotations

import hashlib
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests import Response
from tqdm import tqdm

from .extractors import SUPPORTED_ATTACHMENT_EXTENSIONS, extract_attachment_text
from .settings import Settings
from .state import CrawlState, SavedDocument
from .text_format import (
    clean_text,
    filename_from_document_no,
    legal_text_to_paragraphs,
    paragraphs_to_markdown,
    title_from_parts,
)


DETAIL_RE = re.compile(r"vbpq-van-ban-goc\.aspx\?ItemID=\d+", re.IGNORECASE)
DOCUMENT_NO_RE = re.compile(
    r"((?:Hiến pháp|Bộ luật|Luật|Pháp lệnh|Lệnh|Nghị quyết(?: liên tịch)?|Nghị định|Quyết định|Thông tư(?: liên tịch)?|Chỉ thị)\s+[^,\n\r\t]+?/(?:[^,\n\r\t ]+))",
    re.IGNORECASE,
)
DATE_LABEL_RE = re.compile(r"^(Ban hành|Hiệu lực|Trạng thái|Ngày có hiệu lực):", re.IGNORECASE)


@dataclass
class CrawlReport:
    saved: int = 0
    skipped: int = 0
    failed: int = 0
    scanned_pages: int = 0


@dataclass(frozen=True)
class DocumentInfo:
    source_url: str
    document_no: str
    summary: str
    attachment_urls: tuple[str, ...]
    fallback_paragraphs: tuple[str, ...]


class VBPLCrawler:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.output_dir.mkdir(parents=True, exist_ok=True)
        self.state = CrawlState(settings.state_dir)
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }
        )

    def run(self) -> CrawlReport:
        api_report = self._run_api_crawl()
        if api_report.saved >= self.settings.limit:
            return api_report

        remaining = self.settings.limit - api_report.saved
        original_limit = self.settings.limit
        self.settings.limit = remaining
        html_report = self._run_html_crawl()
        self.settings.limit = original_limit

        return CrawlReport(
            saved=api_report.saved + html_report.saved,
            skipped=api_report.skipped + html_report.skipped,
            failed=api_report.failed + html_report.failed,
            scanned_pages=api_report.scanned_pages + html_report.scanned_pages,
        )

    def _run_api_crawl(self) -> CrawlReport:
        report = CrawlReport()
        page_number = 1

        with tqdm(total=self.settings.limit, desc="Saved documents") as progress:
            while report.saved < self.settings.limit:
                payload = {
                    "pageNumber": page_number,
                    "pageSize": self.settings.page_size,
                    "sortBy": "issueDate",
                    "sortDirection": "desc",
                    "groupVbpl": True,
                    "score": False,
                    "agencyLevel": self.settings.agency_level,
                }
                payload.update(self.settings.api_query)
                payload["pageNumber"] = page_number
                payload["pageSize"] = self.settings.page_size
                try:
                    response = self.session.post(
                        f"{self.settings.api_base_url.rstrip('/')}/qtdc/public/doc/all",
                        json=payload,
                        headers={"Accept": "application/json"},
                        timeout=self.settings.request_timeout,
                    )
                    response.raise_for_status()
                    data = response.json().get("data", {})
                except requests.RequestException:
                    report.failed += 1
                    break

                items = data.get("items") or []
                if not items:
                    break

                report.scanned_pages += 1
                for item in items:
                    if report.saved >= self.settings.limit:
                        break
                    saved = self._process_api_document(item)
                    if saved:
                        report.saved += 1
                        progress.update(1)
                    else:
                        report.skipped += 1

                total = int(data.get("total") or 0)
                if page_number * self.settings.page_size >= total:
                    break
                page_number += 1
                time.sleep(self.settings.delay_seconds)

        return report

    def _run_html_crawl(self) -> CrawlReport:
        report = CrawlReport()
        frontier: deque[str] = deque(self.settings.start_urls)
        seen_pages: set[str] = set()
        seen_details: set[str] = set()

        with tqdm(total=self.settings.limit, desc="Saved documents") as progress:
            while frontier and report.saved < self.settings.limit:
                if report.scanned_pages >= self.settings.max_pages_to_scan:
                    break

                page_url = self._normalize_url(frontier.popleft())
                if page_url in seen_pages or not self._is_allowed_url(page_url):
                    continue

                seen_pages.add(page_url)
                report.scanned_pages += 1

                try:
                    soup = self._fetch_soup(page_url)
                except requests.RequestException:
                    report.failed += 1
                    continue

                detail_urls, next_urls = self._collect_links(page_url, soup)
                for next_url in next_urls:
                    normalized = self._normalize_url(next_url)
                    if normalized not in seen_pages and len(seen_pages) + len(frontier) < self.settings.max_pages_to_scan:
                        frontier.append(normalized)

                for detail_url in detail_urls:
                    detail_url = self._normalize_url(detail_url)
                    if detail_url in seen_details:
                        continue
                    seen_details.add(detail_url)

                    if report.saved >= self.settings.limit:
                        break

                    try:
                        saved = self._process_document(detail_url)
                    except requests.RequestException:
                        report.failed += 1
                        continue
                    except Exception:
                        report.failed += 1
                        continue

                    if saved:
                        report.saved += 1
                        progress.update(1)
                    else:
                        report.skipped += 1

                    time.sleep(self.settings.delay_seconds)

                time.sleep(self.settings.delay_seconds)

        return report

    def _process_api_document(self, item: dict) -> bool:
        detail = self._fetch_api_detail(item)
        if detail:
            item = {**item, **detail}

        doc_type = item.get("docType")
        if isinstance(doc_type, dict):
            doc_type = doc_type.get("name") or doc_type.get("code")
        document_no = clean_text(" ".join(str(part) for part in [doc_type, item.get("docNum")] if part))
        if not document_no:
            document_no = self._find_document_no([str(item.get("title", ""))], str(item.get("id", "")))

        source_url = self._api_source_url(item)
        url_md5 = hashlib.md5(source_url.encode("utf-8")).hexdigest()
        if self._already_saved(document_no, url_md5):
            return False

        title = clean_text(str(item.get("title") or document_no))
        doc_abs = clean_text(str(item.get("docAbs") or ""))
        paragraphs = self._api_detail_paragraphs(item) or legal_text_to_paragraphs(doc_abs) or [title]
        markdown_body = paragraphs_to_markdown(title, paragraphs)
        markdown = (
            f"<!-- Source_URL: {source_url} -->\n"
            f"<!-- URL_MD5: {url_md5} -->\n\n"
            f"{markdown_body}"
        )

        path = self._unique_output_path(document_no)
        path.write_text(markdown, encoding="utf-8")
        self.state.add(
            SavedDocument(
                document_no=document_no,
                source_url=source_url,
                url_md5=url_md5,
                file_path=str(path),
            )
        )
        return True

    def _fetch_api_detail(self, item: dict) -> dict | None:
        document_id = str(item.get("id") or "").strip()
        if not document_id:
            return None

        try:
            response = self.session.get(
                f"{self.settings.api_base_url.rstrip('/')}/qtdc/public/doc/{document_id}",
                headers={"Accept": "application/json"},
                timeout=self.settings.request_timeout,
            )
            response.raise_for_status()
            data = response.json().get("data")
        except (ValueError, requests.RequestException):
            return None

        return data if isinstance(data, dict) else None

    def _api_detail_paragraphs(self, item: dict) -> list[str]:
        content = item.get("documentContent")
        if not isinstance(content, dict):
            return []

        html = str(content.get("content") or "")
        if not html.strip():
            return []

        soup = BeautifulSoup(html, "lxml")
        paragraphs = [clean_text(text) for text in soup.stripped_strings if clean_text(text)]
        return paragraphs

    def _api_source_url(self, item: dict) -> str:
        document_id = str(item.get("id") or "").strip()
        category = "trung-uong" if item.get("isLw") or self.settings.agency_level == "TRUNG_UONG" else "dia-phuong"
        slug = self._slugify(str(item.get("title") or item.get("docNum") or document_id))
        if slug and document_id:
            return f"{self.settings.base_url.rstrip('/')}/van-ban/{category}/{slug}--{document_id}"
        if document_id:
            return f"{self.settings.base_url.rstrip('/')}/van-ban/{category}/{document_id}"
        return self.settings.base_url.rstrip("/")

    def _slugify(self, value: str) -> str:
        import unicodedata

        normalized = unicodedata.normalize("NFKD", value)
        ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
        ascii_text = re.sub(r"[^a-z0-9]+", "-", ascii_text)
        return ascii_text.strip("-")

    def _process_document(self, url: str) -> bool:
        soup = self._fetch_soup(url)
        info = self._extract_document_info(url, soup)
        url_md5 = hashlib.md5(info.source_url.encode("utf-8")).hexdigest()

        if self._already_saved(info.document_no, url_md5):
            return False

        paragraphs = self._extract_document_paragraphs(info)
        title = title_from_parts(info.document_no, info.summary)
        markdown_body = paragraphs_to_markdown(title, paragraphs)
        markdown = (
            f"<!-- Source_URL: {info.source_url} -->\n"
            f"<!-- URL_MD5: {url_md5} -->\n\n"
            f"{markdown_body}"
        )

        path = self._unique_output_path(info.document_no)
        path.write_text(markdown, encoding="utf-8")
        self.state.add(
            SavedDocument(
                document_no=info.document_no,
                source_url=info.source_url,
                url_md5=url_md5,
                file_path=str(path),
            )
        )
        return True

    def _already_saved(self, document_no: str, url_md5: str) -> bool:
        if self.settings.dedupe_by_document_no:
            return self.state.contains(document_no, url_md5)
        return url_md5 in self.state.url_hashes

    def _extract_document_paragraphs(self, info: DocumentInfo) -> list[str]:
        for attachment_url in info.attachment_urls:
            try:
                response = self._get(attachment_url)
            except requests.RequestException:
                continue
            paragraphs = extract_attachment_text(response.content, attachment_url)
            if len(paragraphs) >= 5:
                return paragraphs

        fallback = [text for text in info.fallback_paragraphs if not DATE_LABEL_RE.match(text)]
        return fallback or [info.summary]

    def _extract_document_info(self, url: str, soup: BeautifulSoup) -> DocumentInfo:
        all_text = [clean_text(text) for text in soup.stripped_strings if clean_text(text)]
        document_no = self._find_document_no(all_text, url)
        summary = self._find_summary(all_text, document_no)
        attachments = self._collect_attachment_urls(url, soup)
        fallback = tuple(self._clean_fallback_paragraphs(all_text, document_no))

        return DocumentInfo(
            source_url=url,
            document_no=document_no,
            summary=summary,
            attachment_urls=tuple(attachments),
            fallback_paragraphs=fallback,
        )

    def _find_document_no(self, texts: list[str], url: str) -> str:
        for text in texts:
            match = DOCUMENT_NO_RE.search(text)
            if match:
                return clean_text(match.group(1))

        for text in texts:
            if "/" in text and len(text) <= 90:
                return clean_text(text)

        item_id = re.search(r"ItemID=(\d+)", url, re.IGNORECASE)
        return f"VBPL-{item_id.group(1) if item_id else hashlib.md5(url.encode()).hexdigest()[:10]}"

    def _find_summary(self, texts: list[str], document_no: str) -> str:
        ignored = {
            document_no.lower(),
            "tải về",
            "bản pdf",
            "thuộc tính",
            "lược đồ",
            "vb liên quan",
            "lịch sử",
        }
        for index, text in enumerate(texts):
            if document_no.lower() in text.lower():
                for candidate in texts[index + 1 : index + 6]:
                    normalized = candidate.lower()
                    if normalized not in ignored and not DATE_LABEL_RE.match(candidate) and len(candidate) > 20:
                        return candidate
        return ""

    def _clean_fallback_paragraphs(self, texts: list[str], document_no: str) -> list[str]:
        noise = {
            "liên hệ",
            "sơ đồ cổng thông tin",
            "hướng dẫn khai thác",
            "đăng nhập",
            "lên đầu trang",
            "tải về",
            "bản pdf",
            "thuộc tính",
            "lược đồ",
            "vb liên quan",
            "lịch sử",
        }
        cleaned: list[str] = []
        started = False
        for text in texts:
            lowered = text.lower()
            if document_no.lower() in lowered:
                started = True
            if not started:
                continue
            if lowered in noise or lowered.startswith("cơ sở dữ liệu"):
                continue
            if "This div, which you should delete" in text:
                continue
            cleaned.append(text)
        return cleaned

    def _collect_attachment_urls(self, page_url: str, soup: BeautifulSoup) -> list[str]:
        urls: list[str] = []
        for tag in soup.find_all("a", href=True):
            href = str(tag["href"])
            parsed_path = urlparse(href).path
            suffix = Path(parsed_path).suffix.lower()
            text = clean_text(tag.get_text(" "))
            if suffix in SUPPORTED_ATTACHMENT_EXTENSIONS or "xem nhanh" in text.lower():
                urls.append(self._normalize_url(urljoin(page_url, href)))
        return list(dict.fromkeys(urls))

    def _collect_links(self, page_url: str, soup: BeautifulSoup) -> tuple[list[str], list[str]]:
        detail_urls: list[str] = []
        next_urls: list[str] = []

        for tag in soup.find_all("a", href=True):
            href = str(tag["href"])
            absolute = self._normalize_url(urljoin(page_url, href))
            if not self._is_allowed_url(absolute):
                continue
            if DETAIL_RE.search(absolute):
                detail_urls.append(absolute)
            elif self._looks_like_listing_url(absolute):
                next_urls.append(absolute)

        return list(dict.fromkeys(detail_urls)), list(dict.fromkeys(next_urls))

    def _looks_like_listing_url(self, url: str) -> bool:
        parsed = urlparse(url)
        if parsed.netloc and parsed.netloc != urlparse(self.settings.base_url).netloc:
            return False
        lowered = url.lower()
        if DETAIL_RE.search(lowered):
            return False
        return any(
            marker in lowered
            for marker in (
                "/pages/home.aspx",
                "/pages/vbpq",
                "/pages/search.aspx",
                "/pages/tim-kiem",
                "field=",
                "keyword=",
                "page=",
                "paged=",
                "cqbh=",
                "lvid=",
            )
        )

    def _fetch_soup(self, url: str) -> BeautifulSoup:
        response = self._get(url)
        return BeautifulSoup(response.text, "lxml")

    def _get(self, url: str) -> Response:
        response = self.session.get(url, timeout=self.settings.request_timeout)
        response.raise_for_status()
        return response

    def _normalize_url(self, url: str) -> str:
        url = urldefrag(urljoin(self.settings.base_url, url))[0]
        return url

    def _is_allowed_url(self, url: str) -> bool:
        parsed_base = urlparse(self.settings.base_url)
        parsed = urlparse(url)
        return parsed.netloc == parsed_base.netloc

    def _unique_output_path(self, document_no: str) -> Path:
        base_name = filename_from_document_no(document_no)
        path = self.settings.output_dir / base_name
        if not path.exists():
            return path

        stem = path.stem
        for index in range(2, 1000):
            candidate = self.settings.output_dir / f"{stem}-{index}.md"
            if not candidate.exists():
                return candidate

        raise RuntimeError(f"Cannot find unique output path for {document_no}")
