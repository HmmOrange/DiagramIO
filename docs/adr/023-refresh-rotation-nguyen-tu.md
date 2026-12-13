# ADR-023: Refresh token rotation nguyên tử bằng `UPDATE` có điều kiện

- **Trạng thái:** Accepted
- **Người phụ trách:** C
- **Mục PLAN:** ngoài danh sách PLAN pha 2; ứng với B1 trong `CHECKLIST.md`
- **Phụ thuộc:** không
- **Cờ:** không có

## Bối cảnh

Bản Phase 1 đọc refresh token, kiểm `revoked`, rồi ghi `revoked = true` trong hai bước. Hai request
refresh đồng thời cùng một token đều đọc thấy token còn hiệu lực và cùng nhận cặp token mới, nên
một token bị lộ có thể sinh ra nhiều phiên song song.

## Quyết định

- `RefreshTokenRepository.revokeIfActive(tokenHash, now)` chạy một câu
  `UPDATE ... SET revoked = true WHERE token_hash = :hash AND revoked = false AND expires_at > :now`
  (`RefreshTokenJpaRepository`) và trả về số dòng được cập nhật.
- `AuthService.refresh` chỉ cấp token mới khi đúng 1 dòng được cập nhật, còn lại trả 401.
  Thu hồi token cũ và lưu token mới nằm trong cùng một `TransactionRunner`.
- `now` lấy từ `Clock` được inject.
- Phát hiện dùng lại token và thu hồi cả family là bước sau, thuộc ADR-010.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| `UPDATE` có điều kiện, đếm dòng | Một câu SQL; DB tự tuần tự hóa trên dòng | Không phân biệt token đã xoay với token bị logout | Chọn |
| `SELECT ... FOR UPDATE` rồi ghi | Đọc được trạng thái để xử lý chi tiết | Giữ khóa lâu hơn; hai câu SQL | Loại (cân nhắc lại ở ADR-010 nếu cần) |
| Optimistic lock `@Version` trên token | Có sẵn trong JPA | Thêm cột; lỗi xung đột phải dịch sang 401 | Loại |

## Hệ quả

- **Tốt:** nhiều request đồng thời cùng một token thì chỉ một thành công.
- **Xấu / đánh đổi:** token đã xoay và token bị logout đều trả 401 giống nhau, chưa phát hiện được
  dùng lại. ADR-010 thêm `rotated_at` để phân biệt.
- **Việc kéo theo:** client cần single-flight refresh, nếu không hai tab có thể làm một tab bị đăng xuất.

## Kiểm chứng

- `AuthE2eTest.refreshConcurrentSameTokenOnlyOneSucceedsOthersGet401`: 8 request refresh đồng thời
  cùng một token, đúng 1 thành công, 7 nhận 401 (PostgreSQL thật qua Testcontainers).
- `AuthServiceTest.refreshRevokesOldTokenAndSavesReplacementInsideOneTransaction` và
  `AuthServiceTest.refreshRejectsTokenWhenNoRowIsRevoked`.
- `CHECKLIST.md` mục B1 ghi thêm test lỗi khi lưu token mới thì rollback, token cũ vẫn chưa bị thu hồi.
