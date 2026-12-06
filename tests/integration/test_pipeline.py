"""Real Compose stores; deterministic embeddings/evaluation, no OpenAI requests."""
import json
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select, text

from be_chatbot_core.corpus import index
from be_chatbot_core.corpus.database import CorpusDB, documents, feedback, metadata
from be_chatbot_core.corpus.pipeline import Pipeline
from be_chatbot_core.corpus.storage import CorpusStorage

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DOCKER_INTEGRATION") != "1",
                                reason="Run with compose.test.yaml against Docker stores")


@pytest.fixture
def services(monkeypatch):
    identity = uuid4().hex
    schema = f"test_{identity}"
    db = CorpusDB()
    with db.engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    base_engine = db.engine
    db.engine = base_engine.execution_options(schema_translate_map={None: schema})
    metadata.create_all(db.engine)
    store = CorpusStorage()
    store.bucket = f"test-{identity}"
    store.initialize()
    client = index.qdrant_client()
    monkeypatch.setattr(index, "ALIAS", f"test_{identity}")
    pipelines = []

    def make():
        pipeline = Pipeline(f"test-{identity}-{len(pipelines)}", db=db, store=store, qdrant=client)
        pipeline.dimensions = 2
        pipelines.append(pipeline)
        pipeline.start_run()
        return pipeline

    try:
        yield SimpleNamespace(db=db, store=store, client=client, make=make)
    finally:
        index.set_alias(client, None)
        for pipeline in pipelines:
            if client.collection_exists(pipeline.collection):
                client.delete_collection(pipeline.collection)
        client.close()
        for item in store.client.list_objects(store.bucket, recursive=True):
            store.client.remove_object(store.bucket, item.object_name)
        store.client.remove_bucket(store.bucket)
        with base_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base_engine.dispose()


def stage(pipeline, numbers=(1, 2), changed=False):
    from vbpl_external_crawler.crawler import CrawledDocument
    docs = []
    for number in numbers:
        url = f"https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID={number}"
        body = "Nội dung doanh nghiệp được dùng riêng để kiểm thử hạ tầng. " * 8
        if changed and number == 1:
            body += "Thông tin được cập nhật trong lần chạy mới. " * 8
        docs.append(CrawledDocument(f"vbpl-{number}", url, f"{number}/2020/TEST", "Văn bản kiểm thử",
                                   f"<!-- Source_URL: {url} -->\n# Văn bản kiểm thử\n## Điều 1.\n{body}\n",
                                   {"response.json": b'{"test": true}'}, {"synthetic": True}))
    pipeline.store.put_json(f"{pipeline.prefix}/crawl.json", pipeline._capture(docs))
    pipeline.persist_documents()
    pipeline.build_chunks()
    artifact, rows = pipeline._load_chunks()
    previous = pipeline.db.version(pipeline.id)["base_id"]
    previous = pipeline.db.version(previous)["collection_name"] if previous else None
    embedder = SimpleNamespace(embeddings=SimpleNamespace(create=lambda **kwargs: SimpleNamespace(
        data=[SimpleNamespace(index=i, embedding=[1.0, 0.5]) for i in range(len(kwargs["input"]))])))
    counts = index.index_chunks(pipeline.qdrant, pipeline.collection, rows, pipeline.settings.model,
                                2, previous, 64, embedder)
    pipeline.store.put_json(f"{pipeline.prefix}/chunks/index.json", counts)
    return artifact, counts


def gate(pipeline, monkeypatch, passed=True):
    # Isolate publish mechanics from model quality. Real artifact/point checks still run.
    from be_chatbot_core.corpus import pipeline as module
    with monkeypatch.context() as patch:
        patch.setattr(module, "QdrantRetriever", lambda *args, **kwargs: None)
        patch.setattr(module, "evaluate", lambda *args: {
            "recall_at_5": 1.0 if passed else 0.0, "exact_top_3": passed, "cases": [],
            "evaluation_mode": "synthetic-test-double"})
        pipeline.quality_gate()


def test_migration_created_application_tables():
    db = CorpusDB()
    try:
        assert set(metadata.tables) <= set(inspect(db.engine).get_table_names())
        with db.engine.connect() as connection:
            assert connection.scalar(text("select version_num from alembic_version")) == "0001"
    finally:
        db.engine.dispose()


def test_first_repeat_update_remove_and_rollback(services, monkeypatch):
    first = services.make()
    artifact, counts = stage(first)
    assert counts["embedded"] == artifact["count"]
    gate(first, monkeypatch)
    first.publish_corpus()
    first.publish_corpus()  # A retry must be a no-op.
    assert services.db.active()["id"] == first.id
    repeat = services.make()
    artifact, counts = stage(repeat)
    assert counts["embedded"] == 0
    assert counts["reused"] == artifact["count"]
    assert {doc["change"] for doc in artifact["documents"]} == {"unchanged"}
    gate(repeat, monkeypatch)
    repeat.publish_corpus()
    updated = services.make()
    artifact, counts = stage(updated, changed=True)
    assert {doc["change"] for doc in artifact["documents"]} == {"changed", "unchanged"}
    assert counts["reused"] > 0 and counts["embedded"] > 0
    gate(updated, monkeypatch)
    updated.publish_corpus()
    removed = services.make()
    stage(removed, numbers=(1,), changed=True)
    gate(removed, monkeypatch)
    removed.publish_corpus()
    with services.db.engine.connect() as connection:
        assert connection.scalar(select(documents.c.status).where(documents.c.source_key == "vbpl-2")) == "out_of_scope"
    first.publish_corpus(rollback=True)
    assert services.db.active()["id"] == first.id
    assert index.alias_target(services.client) == first.collection
    with services.db.engine.connect() as connection:
        assert connection.scalar(select(documents.c.status).where(documents.c.source_key == "vbpl-2")) == "indexed"


def test_alias_retry_after_database_commit_failure(services, monkeypatch):
    from sqlalchemy import event
    first = services.make()
    stage(first)
    gate(first, monkeypatch)
    first.publish_corpus()
    candidate = services.make()
    stage(candidate, changed=True)
    gate(candidate, monkeypatch)
    def reject_commit(connection):
        raise RuntimeError("injected commit failure")
    event.listen(services.db.engine, "commit", reject_commit)
    try:
        with pytest.raises(RuntimeError, match="injected commit"):
            candidate.publish_corpus()
    finally:
        event.remove(services.db.engine, "commit", reject_commit)
    assert index.alias_target(services.client) == candidate.collection
    assert services.db.active()["id"] == first.id
    candidate.publish_corpus()
    assert services.db.active()["id"] == candidate.id
    assert index.alias_target(services.client) == candidate.collection


@pytest.mark.parametrize("failure", ["retrieval", "markdown", "raw", "points", "chunks"])
def test_failed_gate_preserves_active_corpus(services, monkeypatch, failure):
    first = services.make()
    stage(first)
    gate(first, monkeypatch)
    first.publish_corpus()
    candidate = services.make()
    artifact, _ = stage(candidate)
    doc = artifact["documents"][0]
    if failure == "markdown":
        services.store.put(doc["normalized_key"], b"tampered")
    elif failure == "raw":
        services.store.put(next(iter(doc["raw_keys"])), b"tampered")
    elif failure == "points":
        services.client.delete(candidate.collection, points_selector=[candidate._load_chunks()[1][0]["chunk_id"]], wait=True)
    elif failure == "chunks":
        services.store.put(artifact["key"], b"tampered")
    with pytest.raises(ValueError):
        gate(candidate, monkeypatch, passed=failure != "retrieval")
    assert not json.loads(services.store.get(f"{candidate.prefix}/reports/quality.json"))["passed"]
    candidate.finalize_run("quality_gate")
    assert services.db.active()["id"] == first.id
    assert index.alias_target(services.client) == first.collection
    assert services.db.version(candidate.id)["status"] == "failed"


def test_interaction_feedback_and_memory(services, monkeypatch):
    pipeline = services.make()
    stage(pipeline)
    gate(pipeline, monkeypatch)
    pipeline.publish_corpus()
    db = services.db
    kwargs = dict(corpus_id=pipeline.id, session_id="test-session", question="Câu hỏi kiểm thử",
                  answer="Trả lời kiểm thử [1]", sources=[{"index": 1, "document_id": "vbpl-1"}],
                  model="test-double", latency_ms=10)
    first = db.record_interaction(**kwargs, cache_hit=None)
    cached = db.record_interaction(**kwargs, cache_hit="exact")
    assert first != cached
    assert len(db.recent_turns("test-session", pipeline.id, 8, 3600)) == 2
    assert db.save_feedback(first, 1, "Tốt")
    assert db.save_feedback(first, -1, "Cập nhật")
    assert not db.save_feedback(uuid4().hex, 1, None)
    with db.engine.connect() as connection:
        assert connection.scalar(select(feedback.c.rating).where(feedback.c.interaction_id == first)) == -1
    assert db.clear_conversation("test-session")
    assert db.recent_turns("test-session", pipeline.id, 8, 3600) == []


def test_bootstrap_inventory_and_chunks(services):
    pipeline = services.make()
    pipeline.crawl_documents(bootstrap=True)
    pipeline.persist_documents()
    pipeline.build_chunks()
    artifact, rows = pipeline._load_chunks()
    assert len(artifact["documents"]) == 473
    assert len(rows) == len({row["chunk_id"] for row in rows})
    assert all(doc["source_metadata"]["raw_status"] == "unavailable" for doc in artifact["documents"])
    print(json.dumps({"bootstrap_documents": len(artifact["documents"]), "bootstrap_chunks": len(rows)}, sort_keys=True))


def test_api_search_cache_sse_feedback_and_clear(services, monkeypatch, request):
    from functools import lru_cache
    from fastapi.testclient import TestClient
    from be_chatbot_core.api import app as api
    from be_chatbot_core.api.corpus_registry import CorpusRegistry
    from be_chatbot_core.config.rag import load_rag_settings
    from be_chatbot_core.rag.service import RAGAnswer, Source, VBPLRAG
    from be_chatbot_core.retrieval.retriever import QdrantRetriever
    from pathlib import Path

    pipeline = services.make()
    stage(pipeline)
    gate(pipeline, monkeypatch)
    pipeline.publish_corpus()
    monkeypatch.setattr(QdrantRetriever, "embed_query", lru_cache()(lambda self, query: (1.0, 0.5)))
    monkeypatch.setenv("SEMANTIC_ASK_CACHE_ENABLED", "false")
    registry = CorpusRegistry(load_rag_settings(Path("config/rag.yaml")), services.db, services.store)
    registry.refresh()
    assert registry.current is not None
    # Keep Redis keys isolated from other runs.
    registry.current.ask_cache_namespace = pipeline.id
    cache = registry.current.ask_cache
    question = f"kiểm thử {pipeline.id}"
    cache_key = cache.make_key(pipeline.id, question, registry.current.rag.settings.top_k)
    # Delete the isolated exact-cache entry even when an assertion fails.
    def clear_cache():
        if cache.client:
            cache.client.delete(cache_key)
    request.addfinalizer(clear_cache)
    source = Source(1, 1.0, "Văn bản kiểm thử", "Điều 1.", "", "https://vbpl.vn/", "test-chunk", "vbpl-1")
    calls = []
    def answer(*args, **kwargs):
        calls.append(True)
        return RAGAnswer("Trả lời giả lập để kiểm thử giao thức [1]", [source])
    monkeypatch.setattr(VBPLRAG, "ask", answer)
    monkeypatch.setattr(api, "CorpusDB", lambda: services.db)
    monkeypatch.setattr(api, "CorpusStorage", lambda: services.store)
    monkeypatch.setattr(api, "CorpusRegistry", lambda *args: registry)
    application = api.create_app()
    with TestClient(application) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200
        assert client.get("/corpus/status").json()["corpus_version"] == pipeline.id
        search = client.post("/search", json={"query": "doanh nghiệp", "top_k": 2})
        assert search.status_code == 200
        assert search.json()["results"][0]["document_id"] in {"vbpl-1", "vbpl-2"}
        body = {"question": question}
        first = client.post("/ask", json=body).json()
        second = client.post("/ask", json=body).json()
        assert first["interaction_id"] != second["interaction_id"]
        assert first["corpus_version"] == pipeline.id
        assert first["sources"][0]["document_id"] == "vbpl-1"
        assert len(calls) == 1
        streamed = client.post("/ask/stream", json=body)
        assert "event: done" in streamed.text and "event: error" not in streamed.text
        done = json.loads(streamed.text.split("event: done\ndata: ")[1].split("\n\n")[0])
        assert done["corpus_version"] == pipeline.id
        assert done["interaction_id"] not in {first["interaction_id"], second["interaction_id"]}
        assert client.post("/feedback", json={"interaction_id": first["interaction_id"], "rating": 1}).status_code == 200
        assert client.post("/feedback", json={"interaction_id": uuid4().hex, "rating": 1}).status_code == 404
        assert client.post("/feedback", json={"interaction_id": first["interaction_id"], "rating": 0}).status_code == 422
        assert client.post("/ask", json={"question": "test", "session_id": "session-test"}).status_code == 200
        assert client.delete("/conversations/session-test").json()["cleared"]
        assert services.db.recent_turns("session-test", pipeline.id, 8, 3600) == []


class CrawlerSession:
    """HTTP fixture: real crawler parsing/pagination, no requests to VBPL."""
    def __init__(self, pages, *, wrong_detail=False):
        self.pages = pages
        self.wrong_detail = wrong_detail
        self.calls = []
        self.closed = False

    def response(self, data):
        from requests import Response
        response = Response()
        response.status_code = 200
        response._content = json.dumps({"data": data}, ensure_ascii=False).encode()
        return response

    def post(self, url, **kwargs):
        page = kwargs["json"]["pageNumber"]
        self.calls.append(("listing", page))
        return self.response(self.pages[page - 1])

    def get(self, url, **kwargs):
        identity = url.rsplit("/", 1)[-1]
        self.calls.append(("detail", identity))
        data = {"id": "999" if self.wrong_detail else identity,
                "title": f"Văn bản thử nghiệm {identity}", "docNum": f"{identity}/2020/TEST",
                "docType": {"name": "Luật"}}
        if identity == "1":
            data["documentContent"] = {"content": "<p>Điều 1. Nội dung thử nghiệm</p><p>" +
                "Doanh nghiệp thực hiện nghĩa vụ theo nội dung giả lập của bộ kiểm thử. " * 12 + "</p>"}
        else:
            data["docAbs"] = "Chỉ có tóm tắt, không được coi là toàn văn."
        return self.response(data)

    def close(self):
        self.closed = True


def make_crawler(monkeypatch, pages, *, wrong_detail=False):
    from vbpl_external_crawler import crawler as module
    from vbpl_external_crawler.settings import Settings
    crawler = module.VBPLCrawler(Settings(page_size=1, delay_seconds=0, max_pages_to_scan=2), local_output=False)
    crawler.session.close()
    session = CrawlerSession(pages, wrong_detail=wrong_detail)
    crawler.session = session
    monkeypatch.setattr(module, "VBPLCrawler", lambda *args, **kwargs: crawler)
    return session


def test_crawler_pagination_raw_storage_quarantine_and_retry(services, monkeypatch):
    session = make_crawler(monkeypatch, [{"total": 2, "items": [{"id": "1"}]},
                                       {"total": 2, "items": [{"id": "2"}]}])
    pipeline = services.make()
    pipeline.crawl_documents()
    pipeline.persist_documents()
    pipeline.build_chunks()
    artifact, rows = pipeline._load_chunks()
    assert session.closed
    assert session.calls == [("listing", 1), ("detail", "1"), ("listing", 2), ("detail", "2")]
    assert {doc["source_key"]: doc["status"] for doc in artifact["documents"]} == {
        "vbpl-1": "indexed", "vbpl-2": "quarantined"}
    assert {row["document_id"] for row in rows} == {"vbpl-1"}
    from be_chatbot_core.corpus.storage import checksum
    for doc in artifact["documents"]:
        assert len(doc["raw_keys"]) == 2
        assert checksum(services.store.get(doc["normalized_key"])) == doc["content_hash"]
        assert all(checksum(services.store.get(key)) == digest for key, digest in doc["raw_keys"].items())
    calls = list(session.calls)
    pipeline.crawl_documents()
    pipeline.persist_documents()
    pipeline.build_chunks()
    assert session.calls == calls
    assert pipeline._load_chunks()[0]["sha256"] == artifact["sha256"]


@pytest.mark.parametrize("failure", ["total_changed", "duplicate", "empty_page", "page_limit", "detail_id"])
def test_crawler_rejects_partial_snapshot(services, monkeypatch, failure):
    second = {"total": 2, "items": [{"id": "2"}]}
    if failure == "total_changed":
        second["total"] = 3
    elif failure == "duplicate":
        second["items"] = [{"id": "1"}]
    elif failure == "empty_page":
        second["items"] = []
    total = 3 if failure == "page_limit" else 2
    if failure == "page_limit":
        second["total"] = total
    session = make_crawler(monkeypatch, [{"total": total, "items": [{"id": "1"}]}, second],
                           wrong_detail=failure == "detail_id")
    pipeline = services.make()
    with pytest.raises(ValueError):
        pipeline.crawl_documents()
    assert session.closed
    assert not services.store.exists(f"{pipeline.prefix}/crawl.json")
    assert services.db.active() is None
