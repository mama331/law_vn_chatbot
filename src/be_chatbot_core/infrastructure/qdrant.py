from __future__ import annotations

from urllib.parse import urlparse

from qdrant_client import QdrantClient


def build_qdrant_client(url: str, api_key: str | None) -> QdrantClient:
    parsed = urlparse(url)
    kwargs: dict = {
        "url": url.rstrip("/"),
        "api_key": api_key,
        "check_compatibility": False,
        "timeout": 120,
    }

    # qdrant-client defaults to REST port 6333 even for https:// URLs.
    # Behind Cloudflare/Caddy, HTTPS normally lives on 443 unless explicitly set.
    if parsed.scheme == "https" and parsed.port is None:
        kwargs["port"] = 443

    return QdrantClient(**kwargs)
