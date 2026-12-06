from contextlib import closing
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient

from be_chatbot_core.corpus.index import alias_target, evaluate, index_chunks, set_alias


class Embeddings:
    def __init__(self):
        self.calls = []
        self.embeddings = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        # Provider response order need not match input order.
        return SimpleNamespace(data=[SimpleNamespace(index=i, embedding=[1.0, float(i + 1)])
                                     for i in reversed(range(len(kwargs["input"])))])


def test_index_reuses_vectors_replaces_payload_and_retries_without_embedding():
    with closing(QdrantClient(":memory:")) as client:
        embedder = Embeddings()
        original = {"chunk_id": str(uuid4()), "text": "unchanged", "source_file": "runs/old/doc.md"}
        counts = index_chunks(client, "old", [original], "test", 2, None, 2, embedder)
        assert counts == {"embedded": 1, "reused": 0, "already_indexed": 0}
        rows = [{**original, "source_file": "runs/new/doc.md"},
                {"chunk_id": str(uuid4()), "text": "new"}]
        counts = index_chunks(client, "new", rows, "test", 2, "old", 2, embedder)
        assert counts == {"embedded": 1, "reused": 1, "already_indexed": 0}
        assert embedder.calls[-1]["input"] == ["new"]
        assert client.retrieve("new", [original["chunk_id"]])[0].payload["source_file"] == "runs/new/doc.md"
        counts = index_chunks(client, "new", rows, "test", 2, "old", 2, embedder)
        assert counts == {"embedded": 0, "reused": 0, "already_indexed": 2}
        assert len(embedder.calls) == 2
        set_alias(client, "old")
        set_alias(client, "new")
        set_alias(client, "new")
        assert alias_target(client) == "new"
        set_alias(client, None)
        assert alias_target(client) is None


def test_invalid_embedding_response_leaves_batch_unwritten():
    embedder = SimpleNamespace(embeddings=SimpleNamespace(create=lambda **_: SimpleNamespace(
        data=[SimpleNamespace(index=1, embedding=[1.0, 2.0])])) )
    with closing(QdrantClient(":memory:")) as client:
        with pytest.raises(ValueError, match="batch indices"):
            index_chunks(client, "candidate", [{"chunk_id": str(uuid4()), "text": "text"}],
                         "test", 2, None, 2, embedder)
        assert client.count("candidate").count == 0


def test_benchmark_does_not_match_partial_document_number():
    retriever = SimpleNamespace(search=lambda *_, **__: [
        SimpleNamespace(payload={"document_no": "159/2020/QH14"}),
        SimpleNamespace(payload={"document_no": "59/2020/QH14"}),
    ])
    result = evaluate(retriever, [{"name": "exact", "query": "law", "document_no": "59/2020/QH14", "exact": True}])
    assert result["cases"][0]["rank"] == 2
    assert result["recall_at_5"] == 1
    assert result["exact_top_3"]


@pytest.mark.parametrize("cases", [[], [{"name": "x", "query": "x", "document_no": "x"}]])
def test_benchmark_requires_exact_cases(cases):
    with pytest.raises(ValueError, match="benchmark"):
        evaluate(None, cases)
