from types import SimpleNamespace

import pytest

from be_chatbot_core.api import corpus_registry
from be_chatbot_core.corpus.storage import checksum


def version(identity, data):
    return {"id": identity, "activated_at": identity, "chunks_key": identity,
            "chunks_sha256": checksum(data), "chunks": 1, "collection_name": identity}


@pytest.fixture
def registry(monkeypatch):
    data = b'{"text": "example"}\n'
    db = SimpleNamespace(active=lambda: version("old", data))
    storage = SimpleNamespace(get=lambda _: data)
    def container(settings, *, version, **kwargs):
        return SimpleNamespace(corpus_id=version["id"], version=version,
                               retriever=SimpleNamespace(qdrant=SimpleNamespace(collection_exists=lambda _: True)))
    monkeypatch.setattr(corpus_registry, "AppContainer", container)
    monkeypatch.setattr(corpus_registry, "KeywordIndex", lambda **kwargs: kwargs)
    return corpus_registry.CorpusRegistry(None, db, storage), data


def test_refresh_keeps_in_flight_snapshot(registry):
    registry, data = registry
    registry.refresh()
    in_flight = registry.current
    registry.db.active = lambda: version("new", data)
    registry.refresh()
    assert registry.current.corpus_id == "new"
    assert in_flight.corpus_id == "old"


@pytest.mark.parametrize("failure", ["checksum", "count", "storage", "database", "collection"])
def test_refresh_failure_preserves_loaded_snapshot(registry, failure, monkeypatch):
    registry, data = registry
    registry.refresh()
    previous = registry.current
    candidate = version("new", data)
    registry.db.active = lambda: candidate
    if failure == "checksum":
        candidate["chunks_sha256"] = "corrupt"
    elif failure == "count":
        candidate["chunks"] = 2
    elif failure in {"storage", "database"}:
        def unavailable(*args):
            raise ConnectionError("offline")
        if failure == "storage":
            registry.storage.get = unavailable
        else:
            registry.db.active = unavailable
    else:
        registry.storage.get = lambda _: data
        # Reject the new collection during construction.
        monkeypatch.setattr(corpus_registry, "AppContainer", lambda *args, **kwargs: SimpleNamespace(
            retriever=SimpleNamespace(qdrant=SimpleNamespace(collection_exists=lambda _: False))))
    registry.refresh()
    assert registry.current is previous


def test_refresh_discards_candidate_if_db_pointer_changes_during_load(registry):
    registry, data = registry
    registry.refresh()
    previous = registry.current
    versions = iter([version("new", data), version("newer", data)])
    registry.db.active = lambda: next(versions)
    registry.refresh()
    assert registry.current is previous
