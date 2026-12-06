BE-CHATBOT-LAW - HO SO THUC HANH LOCAL AI 30/11/2026

Bao cao: output/pdf/bao-cao-thuc-hanh.pdf .
Ma nguon LaTeX: docs/bao-cao-thuc-hanh.tex va docs/sections, docs/figures.
Font: Times New Roman 13pt, A4, bang den trang, anh UI giu mau goc; tat ca trang A4 doc.
Thong tin mon hoc, giang vien, nhom, ho ten/MSSV tren bia de trong de dien.

Khoi dong tu repository:
  powershell -ExecutionPolicy Bypass -File scripts/start-local-ai.ps1
Yeu cau Docker Desktop Linux containers va NVIDIA GPU duoc Docker nhan dien.
Cau hinh da thu: RTX 5070 Ti 16 GB VRAM, RAM khoang 64 GB.
Mo hinh: Ollama, BGE-M3 (1024 chieu), Qwen2.5 7B.
Khong can khoa OpenAI. Can mang khi tai image va mo hinh lan dau.
Luon dung ca compose.yaml va compose.local-ai.yaml khi quan ly stack local.

Giao dien:
  http://127.0.0.1:8080 - Airflow
  http://127.0.0.1:9001 - MinIO
  http://127.0.0.1:8000/docs - Swagger, thu POST /ask
  http://127.0.0.1:8000/ready - readiness
Tai khoan demo local duoc quy dinh trong compose.yaml; khong public cac cong nay.

Corpus da publish: 31c3295fbe7d58d68f774acf0de7bbe5.
Airflow run: local-ai-bootstrap-20261130, thanh cong ca 8 task.
Nhap 473 Markdown, lap chi muc 456 tai lieu, cach ly 17, tao 8013 vector that.
Recall@5: 10/10; truy van so hieu: 3/3 nam top 3.
Khong trigger bootstrap=true lai khi da co corpus active.
DAG giu schedule=None; khong bat cron hay tu chay hang ngay.

Kiem thu mo hinh that khi corpus da publish:
  .venv/Scripts/python.exe scripts/test-local-ai-flow.py
Script ghi du lieu thu, gui feedback thu va xoa session thu cua chinh no.
Bang chung: reports/local-ai-flow.json, local-ai-stream.txt,
local-corpus-run.json, local-models.json, local-airflow-tasks.log.
13 unit + 17 integration test dat; integration dung mock mo hinh.
Hoi dap va SSE local trong local-ai-flow.json goi mo hinh that.
Chua nghiem thu chat luong phap ly, P95 hay rollback corpus that.

Anh UI goc duoc dung truc tiep tu output/screenshots.
Tao lai bang ket qua : py scripts/update-local-report.py.
Bien dich tai thu muc goc:
  tectonic docs/bao-cao-thuc-hanh.tex --outdir output/pdf

File ZIP la ho so bao cao, cau hinh local va bang chung; khong chua toan bo
repository, volume Docker, du lieu Markdown hay trong so mo hinh.
