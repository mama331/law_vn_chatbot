# Step 1: CRAWL 200 FILEs từ trang https://vbpl.vn/

- Tạo một file Excel/CSV nháp (hoặc một mảng Set trong Python) để lưu các số hiệu đã tải thành công nhằm chặn trùng ngay khi đang chạy code
- [Bước 3].Ghi file .md:Tên file: Đặt theo Số hiệu văn bản (đã xóa dấu / và khoảng trắng).Dòng đầu tiên trong file (Dòng số 1): Bạn hãy ghi chính mã MD5 và URL gốc vào đó dưới dạng chú thích (Comment) của Markdown.Nội dung phía dưới: Là nội dung chữ đã được định dạng bằng dấu #, ##, ###.
* Ví dụ bên trong file Nghi-dinh-100-2019-ND-CP.md

```md
<!-- Source_URL: https://vbpl.vn -->
<!-- URL_MD5: 8f9b7c11f6c8d76e737e5d262174c8d7 -->

# Nghị định 100/2019/NĐ-CP Quy định xử phạt vi phạm hành chính trong lĩnh vực giao thông...

## Chương I: Quy định chung
### Điều 1. Phạm vi điều chỉnh
...
```

Sử dụng uv thay vì pip