"""Build report tables from saved evidence; prepare monochrome print assets."""
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def tex(value):
    return str(value).translate(str.maketrans({"\\": r"\textbackslash{}", "_": r"\_", "%": r"\%",
                                             "&": r"\&", "#": r"\#", "$": r"\$",
                                             "{": r"\{", "}": r"\}"}))


def main():
    corpus = json.loads((ROOT / "reports/local-corpus-run.json").read_text(encoding="utf-8"))
    flow = json.loads((ROOT / "reports/local-ai-flow.json").read_text(encoding="utf-8"))
    assert flow["passed"] and corpus["quality"]["passed"]
    lines = [r"\section{Kết quả thực nghiệm ngày 30/11/2026}",
             r"Lượt \path{local-ai-bootstrap-20261130} hoàn tất thành công trên Airflow. Thời gian quan sát giao diện từ 00:39:32 đến 00:42:57 (UTC+7), khoảng 3 phút 25 giây. Riêng bước build collection mất khoảng 143 giây. Lượt này nhập lại tập Markdown có sẵn, không crawl lại toàn bộ website.",
             r"\begin{table}[H]\centering\caption{Kết quả xử lý corpus bằng embedding thật.}",
             r"\begin{tabularx}{\textwidth}{|X|r|}\hline Chỉ tiêu & Kết quả\\\hline",
             r"Văn bản đầu vào & 473\\\hline Văn bản được lập chỉ mục & 456\\\hline Văn bản cách ly & 17\\\hline",
             r"Chunks và vector được tạo mới & 8.013\\\hline Vector dùng lại & 0\\\hline Số chiều vector & 1.024\\\hline",
             r"Recall@5 trên 10 ca & 100\%\\\hline Ca số hiệu đạt top 3 & 3/3\\\hline",
             r"\end{tabularx}\end{table}",
             r"Tất cả vector trong lượt này được tạo bởi BGE-M3 thật. Quality gate đạt và phiên bản được publish; readiness chuyển từ 503 trước khi có corpus sang 200. Kết quả Recall@5 chỉ mô tả bộ 10 câu hỏi cố định hiện có; chưa chứng minh khả năng tổng quát hoặc tính đúng đắn pháp lý của văn bản sinh ra.",
             r"\begin{table}[H]\centering\caption{Thứ hạng nguồn đúng trong bộ đánh giá retrieval.}",
             r"\begin{tabularx}{\textwidth}{|X|c|}\hline Ca thử & Thứ hạng\\\hline"]
    for case in corpus["quality"]["cases"]:
        lines.append(f"{tex(case['name'])} & {case['rank']}" + r"\\\hline")
    lines += [r"\end{tabularx}\end{table}",
              r"\begin{table}[H]\centering\caption{Kiểm tra API với Qwen2.5 7B và BGE-M3 thật.}",
              r"\begin{tabularx}{\textwidth}{|X|c|r|}\hline Thao tác & HTTP & Thời gian (s)\\\hline"]
    for check in flow["checks"]:
        path = check["path"] if not check["path"].startswith("/conversations/") else "/conversations/{session}"
        label = check.get("method", "POST") + " " + path
        lines.append(f"{tex(label)} & {check['status']} & {check['elapsed_seconds']:.3f}" + r"\\\hline")
    lines += [r"\end{tabularx}\end{table}",
              r"Các phép thử xác nhận tìm kiếm có kết quả, hỏi đáp có nguồn và corpus version, ghi feedback, hỏi tiếp theo session và xóa lịch sử. SSE nhận được sự kiện trạng thái, nguồn, delta và done, không có sự kiện error. Đây là kiểm tra hoạt động và hợp đồng dữ liệu; feedback dương trong script là dữ liệu thử, không phải kết quả chấm chất lượng.",
              r"Lượt hỏi đầu có độ trễ khoảng 17,2 giây, lớn hơn mục tiêu ask 15 giây. Số mẫu ít và chưa kiểm soát tải đồng thời, nên chưa thể suy ra P95. Cần đo thêm tải, thời gian khởi động mô hình và độ dài prompt trước khi nghiệm thu hiệu năng.",
              r"Kiểm thử hồi quy sau sửa đổi đạt 13 unit test và 17 integration test. Nhóm integration vẫn dùng mock cho mô hình để kiểm tra tính nhất quán dữ liệu; bộ thử local ở bảng trên gọi mô hình thật. Kiểm tra alembic không phát hiện thao tác migration mới cần bổ sung.",
              r"\needspace{11\baselineskip}\subsection{Ví dụ đầu vào và đầu ra}",
              r"Câu hỏi thử: Theo Điều 12 Luật 59/2020/QH14, người đại diện theo pháp luật của doanh nghiệp là ai?",
              r"Nguồn đứng đầu là Điều 12 của văn bản có định danh \path{vbpl-142847}. API trả lời theo nội dung nguồn, kèm ký hiệu [1], URL nguồn, interaction ID và corpus version. Đoạn dưới được trích từ kết quả thử, không phải đáp án chuẩn do chuyên gia chấm:"]
    answer = next(c["body"]["answer"] for c in flow["checks"] if c["path"] == "/ask")
    lines += [r"\begin{quote}", tex(answer.split("\n\nCăn cứ:")[0]).replace("\n", "\n\n"), r"\end{quote}",
              r"\subsection{Đối chiếu và giới hạn}",
              r"Run ID trong manifest, corpus version của API và collection ứng viên phải khớp. Evidence được lưu tại \path{reports/local-corpus-run.json}, \path{reports/local-ai-flow.json}, \path{reports/local-ai-stream.txt} và \path{reports/local-models.json}. Hồ sơ mô hình ghi digest để đối chiếu bản tải thực tế. Không dùng kết quả thử này để kết luận mọi câu hỏi pháp luật đều được trả lời đúng. Chưa đánh giá thủ công các chỉ tiêu trích dẫn 95\%, thiếu căn cứ tối đa 5\%, P95 hoặc rollback corpus thật.",
              r"\section{Ảnh giao diện thực hành}",
              r"Các hình sau chụp từ Airflow, MinIO, Swagger UI và File Explorer trên máy thực hành. Bản in chuyển ảnh sang thang xám, giữ ảnh gốc trong thư mục screenshots. Không thay nội dung hoặc trạng thái hiển thị."]
    gray_dir = ROOT / "output/screenshots/print"
    gray_dir.mkdir(exist_ok=True)
    images = [
        ("14-airflow-local-success.jpg", "Airflow xác nhận tám task thành công; DAG chạy thủ công."),
        ("15-minio-local-manifest.jpg", "MinIO lưu chunks, bản chuẩn hóa, manifest và báo cáo của lượt local."),
        ("16-chatbot-local-answer.jpg", "Swagger UI: yêu cầu hỏi đáp thật trả HTTP 200 cùng câu trả lời và nguồn."),
        ("10-project-files.png", "Cấu trúc thư mục dự án trong File Explorer."),
        ("11-backend-modules.png", "Các mô-đun backend: API, corpus, embedding, retrieval và RAG."),
    ]
    for filename, caption in images:
        with Image.open(ROOT / "output/screenshots" / filename) as source:
            source.convert("L").save(gray_dir / (Path(filename).stem + ".png"))
        image_path = "../output/screenshots/print/" + Path(filename).stem + ".png"
        options = "width=\\linewidth,height=135mm,keepaspectratio"
        if filename.startswith("16-"):
            options += ",trim=550 0 550 0,clip"
        lines += [r"\begin{landscape}\begin{figure}[p]\centering",
                  r"\includegraphics[" + options + "]{" + image_path + "}",
                  r"\caption{" + caption + "}", r"\end{figure}\end{landscape}"]
    (ROOT / "docs/sections/local-ai-results.tex").write_text("\n\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
