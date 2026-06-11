# Service split

This project is split into two deployable units first:

- `serving-service`: FastAPI runtime for search and chat.
- `ingestion-worker`: background pipeline for crawling, chunking, embedding, and Qdrant upsert.

This keeps the online API small while isolating crawler-only dependencies such as
`beautifulsoup4`, `lxml`, `pypdf`, `python-docx`, and `requests`.

## Serving service

Source modules:

- `src/be_chatbot_core/api`
- `src/be_chatbot_core/rag`
- `src/be_chatbot_core/retrieval`
- `src/be_chatbot_core/infrastructure`

External systems:

- OpenAI for query embeddings and answers.
- Qdrant for vector search and semantic answer cache.
- Redis for answer cache and conversation memory.

Local command:

```bash
make api
```

Container image:

```bash
make docker-build-api
```

Required environment:

```env
OPENAI_API_KEY=...
QDRANT_URL=...
QDRANT_API_KEY=...
```

Optional environment:

```env
REDIS_URL=redis://...
ASK_CACHE_TTL_SECONDS=3600
SEMANTIC_ASK_CACHE_ENABLED=true
CONVERSATION_MEMORY_TTL_SECONDS=86400
```

## Ingestion worker

Source modules:

- `src/vbpl_external_crawler`
- `src/be_chatbot_core/chunking`
- `src/be_chatbot_core/embedding`
- `src/be_chatbot_core/cli/ingest.py`

External systems:

- VBPL public website/API as the crawl source.
- OpenAI for document embeddings.
- Qdrant for vector index writes.

Local commands:

```bash
make ingest-dry-run
make ingest
```

Container image:

```bash
make docker-build-ingestion
```

Run the worker container once:

```bash
make docker-run-ingestion
```

The Makefile mounts local `data/` to `/app/data` so crawler state, Markdown, and
chunk outputs survive the container run.

The worker command is:

```bash
vbpl-ingest --crawl-config config/vbpl.yaml --embedding-config config/embedding.yaml
```

Useful variants:

```bash
vbpl-ingest --skip-crawl
vbpl-ingest --dry-run
vbpl-ingest --limit 50
vbpl-ingest --collection-name vbpl_law_chunks_v2 --recreate-collection
```

Required environment for embedding/upsert:

```env
OPENAI_API_KEY=...
QDRANT_URL=...
QDRANT_API_KEY=...
```

## Later split

When traffic grows, split the serving service again:

- `chat-api-service`: public HTTP/SSE API, auth, request validation.
- `rag-answer-service`: prompt construction, answer generation, cache, memory.
- `retrieval-service`: query embedding, Qdrant retrieval, hybrid keyword scoring.

For now, keeping RAG and retrieval in one serving process avoids a network hop on the hot path.
