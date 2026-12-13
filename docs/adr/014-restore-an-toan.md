# ADR-014: Snapshot để restore an toàn

- **Trạng thái:** Proposed
- **Người phụ trách:** B
- **Mục PLAN:** 14 (tầng 3, P2)
- **Phụ thuộc:** ADR-005
- **Cờ:** không có

## Bối cảnh

`AGENTS.md` yêu cầu snapshot bất biến, và restore phải sao lưu trạng thái hiện tại thành snapshot rồi mới chép snapshot
được chọn vào sơ đồ, trong một transaction. Code hiện tại đã làm đúng:

- Tạo phiên bản: chụp `data` hiện tại của sơ đồ thành snapshot mới kèm ghi chú (khóa dòng, kiểm `version` nếu client gửi).
- Restore: chụp trạng thái hiện tại thành "Auto backup before restoring version N", rồi chép `data` của snapshot được
  chọn vào sơ đồ, `version` của sơ đồ tăng 1. Lỗi giữa chừng thì rollback hết.
- Snapshot bất biến: entity `updatable = false`, repository không có update/delete.

## Quyết định

**Giữ nguyên hành vi nghiệp vụ trên.** Restore luôn tạo một bản sao lưu, không có ngoại lệ.
Việc đưa thao tác chép `data` xuống DB là thay đổi về cách thực hiện, nằm ở ADR-005.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Cột `content_hash` để bỏ qua bản sao lưu trùng khi restore lặp lại | Ít rác trong lịch sử | Đổi logic nghiệp vụ (restore không còn luôn tạo backup, lệch `docs/luong-nghiep-vu.md` §6); thêm cột và trigger | Không làm |
| Trigger DB chặn `UPDATE` trên `diagram_versions` | Bất biến được DB đảm bảo | Code vốn đã không update; thêm ràng buộc mới | Không làm |
| Kiểm quyền trước khi khóa dòng (PLAN B5) | Người không có quyền không giữ khóa của người khác | Đổi thứ tự luồng cũ | Không làm ở đây |
| Dọn định kỳ bản "Auto backup" cũ, quota theo owner (PLAN C7) | Dữ liệu không phình vô hạn | Cần chính sách giữ bao nhiêu bản và job một instance (ShedLock, ADR-019) | Để ADR riêng khi cần |

## Hệ quả

Không đổi hành vi. Lịch sử vẫn có thể tích nhiều bản "Auto backup" khi restore lặp lại; chấp nhận ở pha này.

## Kiểm chứng

Test hiện có: restore sao lưu trạng thái hiện tại rồi chép snapshot, 10 restore đồng thời xếp hàng và đánh số
version liên tục, viewer/người lạ bị từ chối và không ghi gì, snapshot thiếu trả 404 và không ghi gì.
