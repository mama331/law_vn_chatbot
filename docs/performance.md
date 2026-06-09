# Performance Notes

This project has three hot paths:

```text
/search -> query embedding -> Qdrant vector search -> local keyword boost -> response
/ask    -> /search path -> context packing -> OpenAI answer
startup -> config load -> Qdrant/OpenAI clients -> local keyword index
```

## Applied Optimizations

- The local keyword index precomputes normalized fields at startup.
- Keyword search uses an inverted token index, so each query scores only chunks that share query tokens.
- Query embeddings are cached in-process for repeated exact queries.
- `/ask` responses are cached in Redis when `REDIS_URL` is configured.
- Stateless `/ask` also has an optional semantic cache in Qdrant for different phrasings with similar meaning.
- Conversation memory stores recent turns in Redis only for `/ask` requests that send `session_id`.
- API `top_k` overrides are request-scoped and do not mutate shared app settings.
- Crawler dependencies are optional and not installed in the production API image.
- Logs report latency for HTTP, retrieval, embedding, Qdrant, keyword search, merge, context packing, and answer generation.

## Current Local Keyword Benchmark

With `data/embeddings/chunks.jsonl` containing 5,087 chunks:

```text
startup index build: ~2.8s
keyword query:       ~20-38ms
```

The startup cost is acceptable for a long-running API because it removes repeated text normalization from every request.

## Production Runtime

Recommended API process:

```bash
uvicorn be_chatbot_core.api.app:create_app \
  --factory \
  --host 0.0.0.0 \
  --port 8000 \
  --app-dir src \
  --workers 2
```

Use more workers only after checking memory. Each worker builds its own keyword index and has its own in-process query embedding cache.

## Optional Redis Cache

Enable repeated `/ask` response caching:

```bash
export REDIS_URL="redis://127.0.0.1:6379/0"
export REDIS_SOCKET_TIMEOUT_SECONDS=1.5
export ASK_CACHE_TTL_SECONDS=3600
export ASK_CACHE_VERSION=v1
```

Increment `ASK_CACHE_VERSION` after changing the corpus or answer prompt to invalidate old cache entries.

Semantic answer cache defaults:

```bash
export SEMANTIC_ASK_CACHE_ENABLED=true
export SEMANTIC_ASK_CACHE_COLLECTION=vbpl_ask_semantic_cache
export SEMANTIC_ASK_CACHE_THRESHOLD=0.85
export SEMANTIC_ASK_CACHE_TTL_SECONDS=3600
export SEMANTIC_ASK_CACHE_VERSION=v1
```

The semantic cache still embeds the incoming question, then looks for a cached answer in Qdrant. A hit skips document retrieval, context packing, and answer generation.

Short-term conversation memory defaults:

```bash
export CONVERSATION_MEMORY_TTL_SECONDS=86400
export CONVERSATION_MEMORY_MAX_TURNS=8
export CONVERSATION_MEMORY_VERSION=v1
```

Conversation requests bypass answer caches because their context changes after each turn.

## Next-Level Options

- Add a reranker only if retrieval quality needs another lift; it improves quality more than latency.
- Keep Qdrant on localhost/private network behind Caddy, with API key authentication.
- Tune Qdrant collection settings after the corpus grows beyond the current size; for 5k chunks, network and model calls dominate more than vector search.
- Export structured latency logs to your monitoring stack and track p50/p95/p99.
