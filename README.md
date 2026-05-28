# be-chatbot-law

Crawler 200 văn bản từ `https://vbpl.vn/` và lưu thành Markdown theo yêu cầu trong `spec.md`.

## Chạy bằng uv

```bash
uv sync
uv run vbpl-crawl --config config/vbpl.yaml
```

Đổi thư mục lưu Markdown bằng cách sửa `output_dir` trong `config/vbpl.yaml`, hoặc override trực tiếp:

```bash
uv run vbpl-crawl --config config/vbpl.yaml --output-dir /duong/dan/luu/tru
```

Mỗi file `.md` có 2 dòng comment đầu:

```md
<!-- Source_URL: https://vbpl.vn/... -->
<!-- URL_MD5: ... -->
```

Crawler lưu trạng thái vào `state_dir` để chống trùng theo số hiệu văn bản và URL MD5 khi chạy lại.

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

## FastAPI service

Chạy API local:

```bash
uv run vbpl-api --config config/api.yaml
```

Endpoints:

- `GET /health`
- `POST /search` với body `{"query": "...", "top_k": 5}`
- `POST /ask` với body `{"question": "...", "top_k": 6}`
