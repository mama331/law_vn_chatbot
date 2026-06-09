from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Settings:
    base_url: str = "https://vbpl.vn"
    api_base_url: str = "https://vbpl-bientap-gateway.moj.gov.vn/api"
    output_dir: Path = Path("data/vbpl_md")
    state_dir: Path = Path("data/state")
    limit: int = 200
    page_size: int = 50
    agency_level: str = "TRUNG_UONG"
    request_timeout: int = 30
    delay_seconds: float = 0.8
    max_pages_to_scan: int = 2500
    dedupe_by_document_no: bool = True
    api_query: dict[str, Any] = field(default_factory=dict)
    start_urls: list[str] = field(default_factory=lambda: ["https://vbpl.vn/TW/Pages/home.aspx"])
    user_agent: str = "be-chatbot-law-vbpl-crawler/0.1"


def load_settings(path: Path) -> Settings:
    with path.open("r", encoding="utf-8") as file:
        raw: dict[str, Any] = yaml.safe_load(file) or {}

    settings = Settings(
        base_url=str(raw.get("base_url", Settings.base_url)),
        api_base_url=str(raw.get("api_base_url", Settings.api_base_url)),
        output_dir=Path(raw.get("output_dir", Settings.output_dir)),
        state_dir=Path(raw.get("state_dir", Settings.state_dir)),
        limit=int(raw.get("limit", Settings.limit)),
        page_size=int(raw.get("page_size", Settings.page_size)),
        agency_level=str(raw.get("agency_level", Settings.agency_level)),
        request_timeout=int(raw.get("request_timeout", Settings.request_timeout)),
        delay_seconds=float(raw.get("delay_seconds", Settings.delay_seconds)),
        max_pages_to_scan=int(raw.get("max_pages_to_scan", Settings.max_pages_to_scan)),
        dedupe_by_document_no=bool(
            raw.get("dedupe_by_document_no", Settings.dedupe_by_document_no)
        ),
        api_query=dict(raw.get("api_query", {}) or {}),
        start_urls=list(raw.get("start_urls", Settings().start_urls)),
        user_agent=str(raw.get("user_agent", Settings.user_agent)),
    )
    return settings
