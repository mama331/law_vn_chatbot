"""Bounded live probe: one listing and one detail; isolated artifacts, never publish."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from be_chatbot_core.corpus.storage import CorpusStorage, checksum
from be_chatbot_core.chunking import LegalMarkdownChunker
from be_chatbot_core.config.embedding import load_embedding_settings
from be_chatbot_core.corpus.index import build_document_chunks
from be_chatbot_core.corpus.pipeline import validate_chunks
from be_chatbot_core.corpus.storage import json_bytes
from vbpl_external_crawler.crawler import VBPLCrawler
from vbpl_external_crawler.settings import load_settings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="/reports/crawler-live.json")
    args = parser.parse_args()
    started = perf_counter()
    report = {"mode": "live_bounded_probe", "started_at": datetime.now(timezone.utc).isoformat(),
              "scope": "one listing request and at most one detail; no corpus publish",
              "openai_called": False, "published": False}
    crawler = VBPLCrawler(load_settings(Path("config/vbpl_doanh_nghiep.yaml")), local_output=False)
    store = CorpusStorage()
    prefix = f"probes/crawler/{uuid4().hex}"
    report["artifact_prefix"] = prefix
    try:
        url = crawler.settings.api_base_url.rstrip("/")
        listing = crawler.session.post(f"{url}/qtdc/public/doc/all", json={
            "agencyLevel": crawler.settings.agency_level, **crawler.settings.api_query,
            "pageNumber": 1, "pageSize": 1}, timeout=20, headers={"Accept": "application/json"})
        report["listing_http_status"] = listing.status_code
        listing.raise_for_status()
        raw = {"listing.json": listing.content}
        data = listing.json()["data"]
        report["listing_total"] = int(data["total"])
        if not data["items"]:
            raise ValueError("No records returned by source")
        item = data["items"][0]
        identity = str(item.get("id") or "").strip()
        if not identity:
            raise ValueError("Source record has no ID")
        detail = crawler.session.get(f"{url}/qtdc/public/doc/{identity}", timeout=20,
                                     headers={"Accept": "application/json"})
        report["detail_http_status"] = detail.status_code
        detail.raise_for_status()
        content = detail.json()["data"]
        if not isinstance(content, dict) or str(content.get("id") or identity) != identity:
            raise ValueError("Invalid detail identity")
        raw["detail.json"] = detail.content
        document = crawler._normalize_api_item({**item, **content, "id": identity}, raw)
        artifacts = {}
        for name, payload in raw.items():
            key = f"{prefix}/raw/{document.source_key}/{name}"
            store.put(key, payload, "application/json")
            if checksum(store.get(key)) != checksum(payload):
                raise ValueError("Raw artifact checksum mismatch")
            artifacts[key] = checksum(payload)
        key = f"{prefix}/normalized/{document.source_key}.md"
        payload = document.markdown.encode()
        store.put(key, payload, "text/markdown; charset=utf-8")
        if checksum(store.get(key)) != document.content_hash:
            raise ValueError("Normalized artifact checksum mismatch")
        artifacts[key] = document.content_hash
        chunk_count = 0
        token_max = 0
        if document.has_full_text:
            settings = load_embedding_settings(Path("config/embedding_doanh_nghiep.yaml"))
            metadata = {"source_key": document.source_key, "source_url": document.source_url,
                        "document_no": document.document_no, "normalized_key": key, "status": "indexed"}
            rows = build_document_chunks(LegalMarkdownChunker(settings), document.markdown, metadata)
            validate_chunks(rows, [metadata], settings.max_tokens)
            chunks = b"".join(json_bytes(row) + b"\n" for row in rows)
            chunk_key = f"{prefix}/chunks/chunks.jsonl"
            store.put(chunk_key, chunks, "application/x-ndjson")
            if checksum(store.get(chunk_key)) != checksum(chunks):
                raise ValueError("Chunk artifact checksum mismatch")
            artifacts[chunk_key] = checksum(chunks)
            chunk_count = len(rows)
            token_max = max(row["token_count"] for row in rows)
        report.update(status="success", source_key=document.source_key, source_url=document.source_url,
                      document_no=document.document_no, has_full_text=document.has_full_text,
                      artifact_count=len(artifacts), artifact_checksums=artifacts,
                      normalized_bytes=len(payload), checksums_verified=True,
                      chunk_count=chunk_count, chunk_token_max=token_max, embedding_performed=False)
        store.put_json(f"{prefix}/report.json", report)
    except Exception as exc:
        report.update(status="failed", error_type=type(exc).__name__)
    finally:
        crawler.session.close()
        report["elapsed_seconds"] = round(perf_counter() - started, 3)
        Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
    if report["status"] != "success":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
