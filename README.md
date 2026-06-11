# be-chatbot-law

VBPL legal RAG pipeline with Qdrant, FastAPI, and a LangGraph practice workflow.

## External crawler

```bash
uv sync --extra crawler
uv run --extra crawler vbpl-crawl --config config/vbpl.yaml
```

Đổi thư mục lưu Markdown bằng cách sửa `output_dir` trong `config/vbpl.yaml`, hoặc override trực tiếp:

```bash
uv run --extra crawler vbpl-crawl --config config/vbpl.yaml --output-dir /duong/dan/luu/tru
```

Mỗi file `.md` có 2 dòng comment đầu:

```md
<!-- Source_URL: https://vbpl.vn/... -->
<!-- URL_MD5: ... -->
```

Crawler lưu trạng thái vào `state_dir` để chống trùng theo số hiệu văn bản và URL MD5 khi chạy lại.

Code crawler nằm ở `src/vbpl_external_crawler`. Pipeline RAG chính nằm ở `src/be_chatbot_core`.

Crawler dependencies được để trong optional extra `crawler` để production API không phải cài các thư viện chỉ dùng cho crawl như `beautifulsoup4`, `lxml`, `pypdf`, `python-docx`, `requests`.

## Code structure

Các entrypoint, cấu hình và domain modules của pipeline chính được tách theo trách nhiệm:

- `src/be_chatbot_core/api/`: FastAPI app, request/response schema, dependency container.
- `src/be_chatbot_core/cli/`: command-line entrypoints cho crawl, embed, search, ask, eval, LangGraph.
- `src/be_chatbot_core/config/`: YAML config loaders và dataclass settings.
- `src/be_chatbot_core/chunking/`: chunk Markdown pháp luật thành đơn vị embedding.
- `src/be_chatbot_core/embedding/`: OpenAI embedding và upsert Qdrant.
- `src/be_chatbot_core/retrieval/`: Qdrant retrieval, hybrid keyword ranking, dedupe.
- `src/be_chatbot_core/rag/`: RAG answering service, ask cache, conversation memory.
- `src/be_chatbot_core/langgraph/`: LangGraph workflow cho RAG orchestration.
- `src/be_chatbot_core/infrastructure/`: client/helper hạ tầng dùng chung.

Các module cũ như `ask_cli.py`, `retriever.py`, `rag_settings.py` vẫn được giữ làm compatibility wrapper để import cũ không vỡ ngay.

## Service split

Repo hiện được tách theo 2 deployable units:

- `serving-service`: FastAPI + RAG + retrieval runtime, build bằng `Dockerfile`.
- `ingestion-worker`: crawl + chunk + embed + upsert Qdrant, build bằng `Dockerfile.ingestion`.

Xem chi tiết ở `docs/services.md`.

## Makefile quick commands

Các lệnh hay dùng đã được gom vào `Makefile`:

```bash
make sync
make api
make search Q="điều kiện cấp giấy phép ngân hàng"
make ask Q="Quyền của công dân trong việc tiếp cận thông tin gồm những gì?"
make ask-graph Q="Quyền của công dân trong việc tiếp cận thông tin gồm những gì?"
make embed-dry-run
make embed
make sync-crawler
make crawl
make ingest-dry-run
make ingest
make docker-build
make docker-build-ingestion
```

Performance notes and production tuning checklist are in `docs/performance.md`.

Production supports an optional Redis cache for repeated `/ask` requests. See `docs/api.md` for `REDIS_URL`, TTL, and cache-version configuration.

Stateless `/ask` also supports semantic cache in Qdrant, so different phrasings with similar meaning can reuse an existing answer.

The same Redis connection supports optional short-term conversation memory when `/ask` receives a `session_id`.

## Chunking và embedding

Mặc định embedding dùng `text-embedding-3-large` trong `config/embedding.yaml`.

Kiểm tra số chunk trước khi gọi API:

```bash
uv run vbpl-embed --config config/embedding.yaml --dry-run
```

Tạo embedding và upsert vào Qdrant:

```bash
uv run vbpl-embed --config config/embedding.yaml
```

CLI tự đọc `.env` với các biến:

- `OPENAI_API_KEY`
- `QDRANT_URL`
- `QDRANT_API_KEY`

Output phụ:

- `data/embeddings/chunks.jsonl`: chunk + metadata, chưa có vector.
- Qdrant collection mặc định: `vbpl_law_chunks`.

Nếu muốn ghi thêm JSONL có vector:

```bash
uv run vbpl-embed --config config/embedding.yaml --target both
```

## Search thử retrieval

```bash
uv run vbpl-search "điều kiện cấp giấy phép ngân hàng" --top-k 5
```

Kết quả trả về score, tên văn bản, vị trí điều/chương, URL nguồn và đoạn trích. Config nằm ở `config/retrieval.yaml`.

Chạy bộ kiểm tra retrieval mẫu:

```bash
uv run vbpl-eval-retrieval
```

## Hỏi đáp RAG

```bash
uv run vbpl-ask "Quyền của công dân trong việc tiếp cận thông tin gồm những gì?" --show-sources
```

Config model trả lời và giới hạn context nằm ở `config/rag.yaml`.

## LangGraph practice

Branch `feature/LangGraph` có workflow học LangGraph tối giản:

```txt
START -> retrieve -> grade_context -> answer -> END
                              \-> insufficient_context -> END
```

Chạy graph và in từng node:

```bash
uv run vbpl-ask-graph "Quyền của công dân trong việc tiếp cận thông tin gồm những gì?" --trace --show-sources
```

## FastAPI service

Chạy API local:

```bash
uv run vbpl-api --config config/api.yaml
```

Endpoints:

- `GET /health`
- `POST /search` với body `{"query": "...", "top_k": 5}`
- `POST /ask` với body `{"question": "...", "top_k": 6}`

Test bằng command line:

```bash
curl -s http://127.0.0.1:8000/health

curl -s http://127.0.0.1:8000/search \
  -H 'content-type: application/json' \
  -d '{"query":"quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin","top_k":2}'

curl -s http://127.0.0.1:8000/ask \
  -H 'content-type: application/json' \
  -d '{"question":"Quyền và nghĩa vụ của công dân trong việc tiếp cận thông tin gồm những gì?","top_k":4}'
```

## Docker production

Build image:

```bash
make docker-build
```

The Dockerfile uses `python:3.14-alpine` to keep the production runtime small and reduce base-image CVE findings.

Run container:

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

The container listens on `0.0.0.0:8000` internally, but the host binding above exposes it only on localhost. Put Caddy in front of `127.0.0.1:8000` for HTTPS.

## GitHub Actions Docker Hub

Workflow `.github/workflows/docker-publish.yml` builds the Docker image on pull requests and pushes to Docker Hub on `main`, `master`, `v*` tags, or manual dispatch.

Create these GitHub repository secrets:

- `DOCKERHUB_USERNAME`: Docker Hub username.
- `DOCKERHUB_TOKEN`: Docker Hub access token.

Default image name:

```text
<DOCKERHUB_USERNAME>/be-chatbot-law-api
```

Tags pushed:

- `latest` on the default branch.
- branch name, for example `main`.
- git tag, for example `v1.0.0`.
- commit SHA tag, for example `sha-a1b2c3d`.
