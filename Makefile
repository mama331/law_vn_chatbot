SHELL := /bin/sh

Q ?= Quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin gồm những gì?
TOP_K ?= 5
IMAGE ?= be-chatbot-law-api:latest
INGESTION_IMAGE ?= be-chatbot-law-ingestion:latest
CONTAINER ?= be-chatbot-law-api
INGESTION_CONTAINER ?= be-chatbot-law-ingestion
PORT ?= 8000

.PHONY: help sync sync-crawler api health search ask ask-graph eval-retrieval embed-dry-run embed crawl ingest-dry-run ingest compile perf-keyword docker-build docker-build-api docker-build-ingestion docker-run docker-run-ingestion docker-stop clean-pyc

help:
	@printf '%s\n' \
		'Targets:' \
		'  make sync             Install core dependencies' \
		'  make sync-crawler     Install core + crawler dependencies' \
		'  make api              Run FastAPI locally' \
		'  make health           Check local API health' \
		'  make search Q="..."   Test Qdrant retrieval' \
		'  make ask Q="..."      Ask with normal RAG CLI' \
		'  make ask-graph Q="..." Ask with LangGraph workflow' \
		'  make eval-retrieval   Run retrieval eval examples' \
		'  make embed-dry-run    Count chunks before embedding' \
		'  make embed            Embed and upsert to Qdrant' \
		'  make crawl            Run external VBPL crawler' \
		'  make ingest-dry-run   Crawl/chunk without OpenAI or Qdrant writes' \
		'  make ingest           Crawl, chunk, embed, and upsert to Qdrant' \
		'  make compile          Compile-check Python source' \
		'  make perf-keyword     Benchmark local keyword index' \
		'  make docker-build     Build serving API image with Podman' \
		'  make docker-build-api Build serving API image with Podman' \
		'  make docker-build-ingestion Build ingestion worker image with Podman' \
		'  make docker-run       Run API container on 127.0.0.1:8000' \
		'  make docker-run-ingestion Run ingestion worker container once' \
		'  make docker-stop      Remove local API container' \
		'  make clean-pyc        Remove Python bytecode caches'

sync:
	uv sync

sync-crawler:
	uv sync --extra crawler

api:
	uv run vbpl-api --config config/api.yaml

health:
	curl -s http://127.0.0.1:$(PORT)/health

search:
	uv run vbpl-search "$(Q)" --top-k $(TOP_K)

ask:
	uv run vbpl-ask "$(Q)" --show-sources

ask-graph:
	uv run vbpl-ask-graph "$(Q)" --trace --show-sources

eval-retrieval:
	uv run vbpl-eval-retrieval

embed-dry-run:
	uv run vbpl-embed --config config/embedding.yaml --dry-run

embed:
	uv run vbpl-embed --config config/embedding.yaml

crawl:
	uv run --extra crawler vbpl-crawl --config config/vbpl.yaml

ingest-dry-run:
	uv run --extra crawler vbpl-ingest --crawl-config config/vbpl.yaml --embedding-config config/embedding.yaml --dry-run

ingest:
	uv run --extra crawler vbpl-ingest --crawl-config config/vbpl.yaml --embedding-config config/embedding.yaml

compile:
	python3 -m compileall src

perf-keyword:
	uv run python -c "from pathlib import Path; from time import perf_counter; from be_chatbot_core.retriever import KeywordIndex; p=Path('data/embeddings/chunks.jsonl'); s=perf_counter(); idx=KeywordIndex(p); print(f'load_ms={(perf_counter()-s)*1000:.2f} rows={len(idx.rows)} postings={len(idx.postings)}'); q='$(Q)'; s=perf_counter(); r=idx.search(q, 40); print(f'query_ms={(perf_counter()-s)*1000:.2f} results={len(r)}')"

docker-build:
	podman build --pull -t $(IMAGE) .

docker-build-api:
	podman build --pull -t $(IMAGE) .

docker-build-ingestion:
	podman build --pull -f Dockerfile.ingestion -t $(INGESTION_IMAGE) .

docker-run:
	podman run -d --name $(CONTAINER) --restart=always \
		-e OPENAI_API_KEY \
		-e QDRANT_URL \
		-e QDRANT_API_KEY \
		-p 127.0.0.1:$(PORT):8000 \
		$(IMAGE)

docker-run-ingestion:
	podman run --rm --name $(INGESTION_CONTAINER) \
		-e OPENAI_API_KEY \
		-e QDRANT_URL \
		-e QDRANT_API_KEY \
		-v $(CURDIR)/data:/app/data \
		$(INGESTION_IMAGE)

docker-stop:
	-podman rm -f $(CONTAINER)

clean-pyc:
	find src -type d -name __pycache__ -prune -exec rm -rf {} +
