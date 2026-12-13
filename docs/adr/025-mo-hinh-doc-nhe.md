# ADR-025: Mô hình đọc nhẹ cho danh sách và kiểm quyền, không đọc `data`

- **Trạng thái:** Accepted
- **Người phụ trách:** B
- **Mục PLAN:** ngoài danh sách PLAN pha 2; ứng với C1–C4 trong `CHECKLIST.md`
- **Phụ thuộc:** không
- **Cờ:** không có

## Bối cảnh

Ở Phase 1, danh sách sơ đồ, danh sách phiên bản và mọi phép kiểm quyền đều nạp cả aggregate `Diagram`,
gồm cột `data` JSONB tới 2 MB. Một trang 20 sơ đồ có thể kéo hàng chục MB từ DB chỉ để hiện tiêu đề;
một request sửa link chia sẻ cũng đọc toàn bộ JSON chỉ để biết owner.

## Quyết định

- Thêm mô hình đọc riêng trong domain, không có `data`: `DiagramSummary`, `DiagramVersionSummary`,
  `DiagramAccessInfo(id, ownerId, isPublic)` và `PageResult<T>`.
- `DiagramRepository.findByOwnerId` / `findPublicDiagrams` trả `PageResult<DiagramSummary>` bằng JPQL
  constructor projection (`DiagramSummaryRow`); lịch sử phiên bản dùng `findSummaries`.
- `DiagramAccess.requireAccess` kiểm quyền bằng `findAccessInfo`; `require` (nạp đủ) chỉ dùng ở chỗ cần nội dung.
- Index `(owner_id, updated_at DESC, id ASC)` (V4) cho danh sách của owner, thay `idx_diagrams_owner`.
- Hợp đồng `PageResponse` giữ nguyên.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Projection riêng trên cùng bảng (CQRS-lite) | Không thêm bảng; ghi vẫn dùng mô hình đầy đủ | Thêm record và query cần giữ đồng bộ | Chọn |
| Lazy load cột `data` bằng Hibernate | Ít code | Bytecode enhancement; dễ vô tình nạp trong vòng lặp | Loại |
| Bảng/view đọc riêng | Tối ưu đọc mạnh nhất | Phải đồng bộ dữ liệu; quá mức cần ở quy mô hiện tại | Loại |

## Hệ quả

- **Tốt:** danh sách và kiểm quyền không còn phụ thuộc kích thước sơ đồ.
- **Xấu / đánh đổi:** `DiagramAccessInfo` chưa có `version` (kế hoạch C3 ban đầu có). ADR-008 cần thêm trường này.
  Hướng `id ASC` của V4 có thể không khớp keyset cursor (ADR-004).
- **Việc kéo theo:** index còn thiếu (`diagram_shares(diagram_id)`, partial `is_public`, `pg_trgm`) thuộc ADR-003.

## Kiểm chứng

- Test không đọc `data`: `DiagramE2eTest.listMyDiagramsReturnsPageOfOwnDiagramsWithoutData`,
  `DiagramE2eTest.listPublicDiagramsAnonymousReturnsOnlyPublicWithoutData`,
  `VersionE2eTest.listVersionsOwnerReturnsNewestFirstWithoutData`,
  `DiagramVersionControllerTest.listReturnsSummariesWithoutData`.
- `DiagramAccessTest` đối chiếu `require` và `requireAccess` cho owner, editor, viewer, khách (401/403/404)
  và kiểm `requireAccess` không gọi `findById`.
- Chưa có `EXPLAIN (ANALYZE, BUFFERS)` trước/sau; B bổ sung trong ADR-003.
