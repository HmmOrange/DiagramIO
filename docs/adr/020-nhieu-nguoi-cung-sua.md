# ADR-020: Nhiều người cùng sửa một sơ đồ

- **Trạng thái:** Proposed
- **Người phụ trách:** Chưa gán
- **Mục PLAN:** 20 (tầng 6, P3)
- **Phụ thuộc:** ADR-001, ADR-006, ADR-017
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Cần ADR đổi phạm vi (AGENTS.md hiện cấm WebSocket/CRDT/OT), WebSocket qua nginx và Redis pub/sub giữa các instance. Nếu được duyệt thì C làm spike Yjs.

## Câu hỏi cần chốt

PLAN yêu cầu chốt các câu này trước khi làm:

- [ ] Chủ sản phẩm có đổi phạm vi để làm cộng tác thời gian thực không? Nếu không thì ADR này chuyển `Rejected`.
- [ ] Nếu có: CRDT (Yjs), OT, hay khóa theo phiên (một người sửa, người khác xem)?
- [ ] Quan hệ với optimistic lock `version` hiện tại và lịch sử phiên bản.

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `TODO`, điều kiện đạt, kết quả.
