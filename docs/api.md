# API Command Line Guide

This guide covers local API testing and production container deployment.

## Run Locally

Start the FastAPI service:

```bash
make api
```

The default local URL is:

```text
http://127.0.0.1:8000
```

## Test Health

```bash
curl -s http://127.0.0.1:8000/health
```

Expected:

```json
{"status":"ok"}
```

## Test Search

```bash
curl -s http://127.0.0.1:8000/search \
  -H 'content-type: application/json' \
  -d '{
    "query": "quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin",
    "top_k": 2
  }'
```

This endpoint returns retrieved chunks from Qdrant.

## Test Ask

```bash
curl -s http://127.0.0.1:8000/ask \
  -H 'content-type: application/json' \
  -d '{
    "question": "Quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin gồm những gì?",
    "top_k": 4
  }'
```

This endpoint returns an answer and cited sources.

## Test Ask Streaming

`/ask/stream` accepts the same JSON body as `/ask` and returns Server-Sent Events.
Use `fetch()` from the frontend because native `EventSource` does not support POST bodies.

```bash
curl -N http://127.0.0.1:8000/ask/stream \
  -H 'content-type: application/json' \
  -d '{
    "question": "Quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin gồm những gì?",
    "top_k": 4
  }'
```

Event types:

```text
status   {"message":"Đang tìm nguồn phù hợp..."}
sources  {"sources":[...]}
delta    {"text":"..."}
done     {"answer":"...","sources":[...]}
error    {"message":"..."}
```

Minimal frontend parser:

```js
const response = await fetch("/ask/stream", {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({ question, top_k: 4, session_id }),
});

const reader = response.body.getReader();
const decoder = new TextDecoder();
let buffer = "";

while (true) {
  const { value, done } = await reader.read();
  if (done) break;

  buffer += decoder.decode(value, { stream: true });
  const events = buffer.split("\n\n");
  buffer = events.pop() || "";

  for (const raw of events) {
    const event = raw.match(/^event: (.+)$/m)?.[1];
    const dataText = raw.match(/^data: (.+)$/m)?.[1];
    if (!event || !dataText) continue;

    const data = JSON.parse(dataText);
    if (event === "sources") setSources(data.sources);
    if (event === "delta") appendAnswer(data.text);
    if (event === "done") finalizeAnswer(data.answer, data.sources);
    if (event === "error") showError(data.message);
  }
}
```

## Required Environment

The API reads `.env` in local development. Required values:

```env
OPENAI_API_KEY=...
QDRANT_URL=https://qdrant.yeulaptrinh.edu.vn
QDRANT_API_KEY=...
```

Optional Redis `/ask` cache:

```env
REDIS_URL=redis://127.0.0.1:6379/0
REDIS_SOCKET_TIMEOUT_SECONDS=1.5
ASK_CACHE_TTL_SECONDS=3600
ASK_CACHE_VERSION=v1
SEMANTIC_ASK_CACHE_ENABLED=true
SEMANTIC_ASK_CACHE_COLLECTION=vbpl_ask_semantic_cache
SEMANTIC_ASK_CACHE_THRESHOLD=0.85
SEMANTIC_ASK_CACHE_TTL_SECONDS=3600
SEMANTIC_ASK_CACHE_VERSION=v1
CONVERSATION_MEMORY_TTL_SECONDS=86400
CONVERSATION_MEMORY_MAX_TURNS=8
CONVERSATION_MEMORY_VERSION=v1
```

`REDIS_URL` also enables short-term conversation memory.
Semantic `/ask` cache uses Qdrant to match different phrasings with similar meaning.

## Test Conversation Memory

Pass a stable `session_id` for follow-up questions:

```bash
curl -s http://127.0.0.1:8000/ask \
  -H 'content-type: application/json' \
  -d '{
    "session_id": "demo-user-001",
    "question": "Công dân có quyền gì khi tiếp cận thông tin?",
    "top_k": 4
  }'

curl -s http://127.0.0.1:8000/ask \
  -H 'content-type: application/json' \
  -d '{
    "session_id": "demo-user-001",
    "question": "Còn nghĩa vụ thì sao?",
    "top_k": 4
  }'
```

Clear the session when the user starts a new conversation:

```bash
curl -s -X DELETE http://127.0.0.1:8000/conversations/demo-user-001
```

Requests without `session_id` remain stateless and can use the Redis answer cache.
Semantic answer cache is also stateless-only. Conversation requests bypass answer caches because their context changes after each turn.

## Build Production Image

The project includes a production `Dockerfile`.

The image uses `python:3.14-alpine` to keep the runtime smaller and reduce OS-level CVE noise compared with Debian-based slim images.

Build with Podman:

```bash
make docker-build
```

Or with Docker:

```bash
docker build -t be-chatbot-law-api:latest .
```

## Run Production Container

Bind only to localhost on the host. Let Caddy handle public HTTPS.

With explicit environment variables:

```bash
podman run -d \
  --name be-chatbot-law-api \
  --restart=always \
  -e OPENAI_API_KEY="..." \
  -e QDRANT_URL="https://qdrant.yeulaptrinh.edu.vn" \
  -e QDRANT_API_KEY="..." \
  -e REDIS_URL="redis://host.containers.internal:6379/0" \
  -p 127.0.0.1:8000:8000 \
  be-chatbot-law-api:latest
```

Or with an env file stored on the server:

```bash
podman run -d \
  --name be-chatbot-law-api \
  --restart=always \
  --env-file .env \
  -p 127.0.0.1:8000:8000 \
  be-chatbot-law-api:latest
```

Test:

```bash
curl -s http://127.0.0.1:8000/health
```

## Caddy Reverse Proxy

Example:

```caddyfile
api.yeulaptrinh.edu.vn {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8000
}
```

Reload Caddy:

```bash
sudo caddy reload --config /etc/caddy/Caddyfile
```

## Podman Quadlet Example

For production, systemd/Quadlet is better than manually running `podman run`.

Create:

```bash
sudo mkdir -p /etc/containers/systemd
sudo nano /etc/containers/systemd/be-chatbot-law-api.container
```

Example file:

```ini
[Unit]
Description=BE Chatbot Law API
After=network-online.target
Wants=network-online.target

[Container]
Image=localhost/be-chatbot-law-api:latest
ContainerName=be-chatbot-law-api
PublishPort=127.0.0.1:8000:8000
Environment=OPENAI_API_KEY=...
Environment=QDRANT_URL=https://qdrant.yeulaptrinh.edu.vn
Environment=QDRANT_API_KEY=...
Environment=REDIS_URL=redis://host.containers.internal:6379/0
Environment=REDIS_SOCKET_TIMEOUT_SECONDS=1.5
Environment=ASK_CACHE_TTL_SECONDS=3600
Environment=ASK_CACHE_VERSION=v1
Environment=SEMANTIC_ASK_CACHE_ENABLED=true
Environment=SEMANTIC_ASK_CACHE_COLLECTION=vbpl_ask_semantic_cache
Environment=SEMANTIC_ASK_CACHE_THRESHOLD=0.85
Environment=SEMANTIC_ASK_CACHE_TTL_SECONDS=3600
Environment=SEMANTIC_ASK_CACHE_VERSION=v1
Environment=CONVERSATION_MEMORY_TTL_SECONDS=86400
Environment=CONVERSATION_MEMORY_MAX_TURNS=8
Environment=CONVERSATION_MEMORY_VERSION=v1

[Service]
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Start:

```bash
sudo systemctl daemon-reload
sudo systemctl start be-chatbot-law-api.service
sudo systemctl status be-chatbot-law-api.service --no-pager
```

If your systemd refuses to enable generated Quadlet units directly, create the install symlink:

```bash
sudo mkdir -p /etc/systemd/system/multi-user.target.wants
sudo ln -sf /etc/containers/systemd/be-chatbot-law-api.container \
  /etc/systemd/system/multi-user.target.wants/be-chatbot-law-api.container
sudo systemctl daemon-reload
```

## Notes

- Do not bake `.env` into the image.
- The Docker image does not require a `.env` file. It only requires the environment variables to exist at runtime.
- The production image installs core API/RAG dependencies only. Crawler-only dependencies are optional under `uv sync --extra crawler`.
- The production image starts Uvicorn with `2` workers. Each worker keeps its own keyword index and query embedding cache.
- Redis caching is optional. Without `REDIS_URL`, `/ask` works normally without caching.
- Semantic answer cache is optional and uses Qdrant. It can reuse answers for different stateless questions when embedding similarity is above `SEMANTIC_ASK_CACHE_THRESHOLD`.
- Short-term conversation memory is optional. Requests with `session_id` keep recent turns in Redis; requests without it stay stateless.
- Do not expose port `8000` publicly; bind it to `127.0.0.1`.
- Use Caddy for HTTPS.
- Keep Qdrant behind HTTPS and API key authentication.
- Rebuild regularly so the image picks up patched Alpine and Python base layers.
