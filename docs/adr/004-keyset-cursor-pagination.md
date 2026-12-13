# ADR-004: Keyset cursor pagination cho danh sách sơ đồ

- **Trạng thái:** Proposed
- **Người phụ trách:** B
- **Mục PLAN:** 4 (tầng 3, P2)
- **Phụ thuộc:** ADR-003, ADR-017
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: `cursor` + `limit`, giữ `page`/`size`; `(updated_at, id) < (:t, :id)`, `limit+1`, cursor opaque cắt micro-giây. Đổi hợp đồng API: cập nhật OpenAPI và sinh lại client frontend.

## Câu hỏi cần chốt

PLAN yêu cầu chốt các câu này trước khi làm:

- [ ] Giữ `page`/`size` song song với `cursor` tới khi nào? Frontend chuyển sang cursor lúc nào?
- [ ] Hướng sắp xếp: V4 đang là `(owner_id, updated_at DESC, id ASC)`, cursor cần `id DESC`. Thay index V4 hay đổi hướng?
- [ ] Khi dùng cursor có bỏ `totalElements` (tránh `COUNT(*)`) không? Frontend có cần tổng số không?
- [ ] Định dạng cursor opaque (base64 của `updated_at` cắt micro-giây + `id`) và mã lỗi khi cursor hỏng (400).

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-data.ipynb`, điều kiện đạt, kết quả.
