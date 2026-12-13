# ADR-NNN: Tiêu đề ngắn, nói điều được quyết định

<!--
Cách dùng mẫu (xem README.md cùng thư mục):
1. Copy file thành NNN-ten-ngan.md. NNN là số mục trong PLAN.md (001–020); quyết định ngoài PLAN lấy số kế tiếp từ 021.
2. Giữ nguyên 5 mục "##" bắt buộc, đúng thứ tự. Được thêm mục khác (vd. "## Câu hỏi cần chốt").
3. Thêm một dòng vào bảng trong README.md; tiêu đề, trạng thái và người phụ trách phải khớp với file này.
4. Chạy `python scripts/check_adr.py` trước khi mở PR.
Xóa khối chú thích này khi viết ADR thật.
-->

- **Trạng thái:** Proposed
- **Người phụ trách:** A | B | C
- **Mục PLAN:** số mục (tầng, ưu tiên)
- **Phụ thuộc:** ADR-NNN, ... (hoặc "không")
- **Cờ:** `app.features.<vùng>.<tên>` (mặc định tắt), hoặc "không có"

## Bối cảnh

Vấn đề là gì, xảy ra ở đâu trong code (`file:dòng`), thuộc tính chất lượng nào bị ảnh hưởng
(hiệu năng, khả dụng, bảo mật, khả năng sửa đổi...). Nếu đã có số đo thì ghi số đo hiện tại.
Ràng buộc từ AGENTS.md hoặc hợp đồng API.

## Quyết định

Chúng ta sẽ ... (viết ở thể chủ động, cụ thể tới mức người khác làm theo được:
thành phần nào, cấu hình nào, migration nào, hợp đồng API đổi gì).

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Phương án được chọn | | | Chọn |
| Phương án khác | | | Loại vì ... |

## Hệ quả

- **Tốt:** ...
- **Xấu / đánh đổi:** ...
- **Việc kéo theo:** test, OpenAPI, tài liệu, việc của người khác (ghi rõ người).

## Kiểm chứng

- **Giả thuyết:** nếu bật quyết định này thì chỉ số X đổi từ ... thành ...
- **Cách đo:** notebook `notebooks/...ipynb`, kịch bản nào, tải bao nhiêu, cờ bật/tắt ra sao.
- **Điều kiện đạt:** ngưỡng cụ thể (vd. p95 ≤ 100 ms ở 200 req/s, 0 lỗi 5xx).
- **Kết quả:** bảng trước/sau, kèm commit, máy chạy, giá trị cờ. ADR chỉ chuyển sang
  `Accepted` khi mục này đã có kết quả (hoặc test tự động chứng minh, với quyết định không đo được).
