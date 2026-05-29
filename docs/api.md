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

## Required Environment

The API reads `.env` in local development. Required values:

```env
OPENAI_API_KEY=...
QDRANT_URL=https://qdrant.yeulaptrinh.edu.vn
QDRANT_API_KEY=...
```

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
- Do not expose port `8000` publicly; bind it to `127.0.0.1`.
- Use Caddy for HTTPS.
- Keep Qdrant behind HTTPS and API key authentication.
- Rebuild regularly so the image picks up patched Alpine and Python base layers.
