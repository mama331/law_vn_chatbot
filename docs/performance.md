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
- API `top_k` overrides are request-scoped and do not mutate shared app settings.
- Crawler dependencies are optional and not installed in the production API image.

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
uvicorn be_chatbot_core.api:create_app \
  --factory \
  --host 0.0.0.0 \
  --port 8000 \
  --app-dir src \
  --workers 2
```

Use more workers only after checking memory. Each worker builds its own keyword index and has its own in-process query embedding cache.

## Next-Level Options

- Put a small Redis cache in front of repeated `/ask` responses if users often ask the same questions.
- Add a reranker only if retrieval quality needs another lift; it improves quality more than latency.
- Keep Qdrant on localhost/private network behind Caddy, with API key authentication.
- Tune Qdrant collection settings after the corpus grows beyond the current size; for 5k chunks, network and model calls dominate more than vector search.
- Track latency separately for embedding, Qdrant, keyword merge, and answer generation before changing infrastructure.
