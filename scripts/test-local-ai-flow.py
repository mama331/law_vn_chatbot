"""Exercise the published corpus with real local models; save reproducible evidence."""
import json
from datetime import datetime
from pathlib import Path
from time import perf_counter

import httpx


def main():
    root = Path(__file__).resolve().parents[1]
    evidence = {"tested_at": datetime.now().isoformat(), "provider": "ollama", "checks": []}
    destination = root / "reports/local-ai-flow.json"
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=240) as client:
        def request(method, path, body=None):
            start = perf_counter()
            response = client.request(method, path, json=body)
            row = {"method": method, "path": path, "request": body, "status": response.status_code,
                   "elapsed_seconds": round(perf_counter() - start, 3), "body": response.json()}
            evidence["checks"].append(row)
            destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
            response.raise_for_status()
            return row["body"]

        request("GET", "/ready")
        request("GET", "/corpus/status")
        request("POST", "/search", {"query": "Người đại diện theo pháp luật Điều 12 Luật 59/2020/QH14", "top_k": 5})
        answer = request("POST", "/ask", {
            "question": "Theo Điều 12 Luật 59/2020/QH14, người đại diện theo pháp luật của doanh nghiệp là ai?",
            "session_id": "local-ai-practice-20261130", "top_k": 4})
        assert answer["answer"].strip() and answer["sources"] and answer["corpus_version"]
        request("POST", "/feedback", {"interaction_id": answer["interaction_id"], "rating": 1,
                                        "note": "Kiểm thử hợp đồng API; không phải chấm chất lượng pháp lý."})
        request("POST", "/ask", {"question": "Người này có trách nhiệm gì theo Điều 13 cùng luật?",
                                   "session_id": "local-ai-practice-20261130", "top_k": 4})
        start = perf_counter()
        with client.stream("POST", "/ask/stream", json={
                "question": "Điều 24 Luật 59/2020/QH14 quy định nội dung điều lệ công ty như thế nào?",
                "session_id": "local-ai-stream-20261130", "top_k": 4}) as response:
            response.raise_for_status()
            lines = list(response.iter_lines())
        stream_text = "\n".join(lines)
        (root / "reports/local-ai-stream.txt").write_text(stream_text, encoding="utf-8")
        assert "event: done" in stream_text and "event: delta" in stream_text and "event: error" not in stream_text
        evidence["checks"].append({"path": "/ask/stream", "status": response.status_code,
                                    "elapsed_seconds": round(perf_counter() - start, 3),
                                    "events": [line for line in lines if line.startswith("event:")]})
        request("DELETE", "/conversations/local-ai-practice-20261130")
    evidence["passed"] = True
    destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(destination)


if __name__ == "__main__":
    main()
