# Architecture Decision Records (ADR)

Mỗi quyết định kiến trúc có một file riêng trong thư mục này. Quy trình được chốt ở
[ADR-017](017-quy-trinh-adr.md); mẫu ở [000-template.md](000-template.md).

## Quy ước ngắn

- **Tên file:** `NNN-ten-ngan.md` (chữ thường, không dấu, nối bằng `-`).
  - NNN trùng số mục trong [PLAN.md](../../claude/PLAN.md) (001–020).
  - Quyết định ngoài PLAN lấy số kế tiếp từ 021. Không dùng lại số đã cấp.
- **Năm mục bắt buộc, đúng thứ tự:** Bối cảnh → Quyết định → Phương án đã cân nhắc → Hệ quả → Kiểm chứng.
  Được thêm mục khác, ví dụ "Câu hỏi cần chốt".
- **Trạng thái:**
  - `Proposed`: đang soạn hoặc chờ chốt; code có thể đã nằm sau cờ.
  - `Accepted`: đã chốt và Kiểm chứng có kết quả. Quyết định "không làm" cũng là `Accepted`.
  - `Rejected`: đề xuất bị bác.
  - `Superseded by ADR-NNN`: bị ADR khác thay.
  - `Deprecated`: không còn áp dụng.
- **Sau khi `Accepted`:** không sửa mục Quyết định; muốn đổi thì viết ADR mới. Vẫn được bổ sung số đo vào Kiểm chứng.
- **Mỗi người chỉ sửa file và dòng bảng của mình.** Tiêu đề, trạng thái, người phụ trách trong bảng phải
  khớp file chi tiết.
- **Kiểm trước khi mở PR:** `python scripts/check_adr.py` (CI chạy job `adr`).

## Quy trình cho một mục trong PLAN

1. Mở file `NNN-*.md` của mục mình (đã có khung `Proposed`), điền Bối cảnh, trả lời "Câu hỏi cần chốt" nếu có.
2. Viết Quyết định và Phương án đã cân nhắc, mở PR để người khác góp ý trước khi code nhiều.
3. Code sau cờ `app.features.<vùng>.*` (ADR-016), đo bằng notebook của mình.
4. Ghi kết quả vào Kiểm chứng, chuyển trạng thái sang `Accepted` (hoặc `Rejected`) ở cả file và bảng.

## Bảng tóm tắt

Người phụ trách theo [PLAN.md](../../claude/PLAN.md): A là triển khai và hạ tầng, B là dữ liệu và
đường ghi, C là đường đọc, cache, phiên và quan sát.

### Theo mục PLAN (001–020)

| ADR | Tiêu đề | Trạng thái | Người phụ trách | Ưu tiên |
|---|---|---|---|---|
| [001](001-nginx-nhieu-instance.md) | Nginx gateway trước nhiều instance app | Proposed | A | P1 |
| [002](002-graceful-shutdown-rolling-update.md) | Graceful shutdown và rolling update | Proposed | A | P1 |
| [003](003-index-database.md) | Rà soát và bổ sung index | Proposed | B | P1 |
| [004](004-keyset-cursor-pagination.md) | Keyset cursor pagination cho danh sách sơ đồ | Proposed | B | P2 |
| [005](005-snapshot-restore-chep-jsonb-trong-db.md) | Snapshot và restore chép JSONB ngay trong DB | Proposed | B | P2 |
| [006](006-cache-so-do.md) | Cache sơ đồ (Caffeine, Redis) | Proposed | C | P2 |
| [007](007-cache-token-chia-se.md) | Cache token chia sẻ và thu hồi ngay | Proposed | C | P3 |
| [008](008-etag-304.md) | ETag và 304 cho đọc sơ đồ | Proposed | C | P2 |
| [009](009-gzip.md) | Gzip phản hồi | Proposed | A | P2 |
| [010](010-refresh-token-family.md) | Refresh token family và phát hiện dùng lại | Proposed | C | P1 |
| [011](011-gioi-han-body-413.md) | Trả 413 trước khi parse body | Accepted | A | P0 |
| [012](012-file-deploy-va-secret.md) | File deploy và quản lý secret | Accepted | A | P0 |
| [013](013-cors-allowlist.md) | CORS allowlist | Accepted | A | P1 |
| [014](014-restore-an-toan.md) | Snapshot để restore an toàn | Proposed | B | P2 |
| [015](015-actuator-prometheus.md) | Actuator và Prometheus | Proposed | C | P0 |
| [016](016-feature-flag-ablation.md) | Quy ước cờ `app.features.*` để đo ablation trên cùng một bản build | Accepted | C | P1 |
| [017](017-quy-trinh-adr.md) | Ghi quyết định kiến trúc bằng ADR trong repo, kiểm cấu trúc bằng CI | Accepted | C | P0 |
| [018](018-backup-replica-sharding-db.md) | Backup, replica và sharding cho DB | Proposed | A + B | P3 |
| [019](019-clustering-deploy.md) | Clustering cho deploy | Proposed | Chưa gán | P3 |
| [020](020-nhieu-nguoi-cung-sua.md) | Nhiều người cùng sửa một sơ đồ | Proposed | Chưa gán | P3 |

### Quyết định đã có trước pha 2 (ghi lại hồi tố)

| ADR | Tiêu đề | Trạng thái | Người phụ trách | Ghi chú |
|---|---|---|---|---|
| [021](021-frontend-spa-trong-repo.md) | Đưa frontend SPA vào phạm vi, đặt trong `web/` của cùng repo | Proposed | Cả nhóm | Cần chốt, `AGENTS.md` chưa cập nhật |
| [022](022-openapi-la-hop-dong.md) | OpenAPI sinh từ code là hợp đồng API, khóa bằng CI ở cả hai đầu | Accepted | Cả nhóm | |
| [023](023-refresh-rotation-nguyen-tu.md) | Refresh token rotation nguyên tử bằng `UPDATE` có điều kiện | Accepted | C | Nền cho ADR-010 |
| [024](024-rate-limit-auth-va-bulkhead-bcrypt.md) | Rate limit `/auth/*` trong bộ nhớ và bulkhead cho BCrypt | Accepted | C | Sai khi nhiều instance, xem ADR-001 |
| [025](025-mo-hinh-doc-nhe.md) | Mô hình đọc nhẹ cho danh sách và kiểm quyền, không đọc `data` | Accepted | B | |
| [026](026-co-cho-toi-uu-da-co.md) | Cờ ablation cho các mô hình đọc nhẹ đã có, mặc định bật | Proposed | C | Bổ sung ADR-016; chờ integration test trên CI |
| [027](027-uuidv7-sinh-o-ung-dung.md) | Id UUIDv7 do ứng dụng sinh | Accepted | Cả nhóm | Thêm `DiagramRepository.insert()`, V6 bỏ default DB |

### Quyết định phải chốt trước khi làm

- [ADR-004](004-keyset-cursor-pagination.md): đổi hợp đồng phân trang, hướng sắp xếp so với index V4.
- [ADR-007](007-cache-token-chia-se.md): có cache token chia sẻ hay không.
- [ADR-020](020-nhieu-nguoi-cung-sua.md): có đổi phạm vi sang cộng tác thời gian thực hay không.
- [ADR-021](021-frontend-spa-trong-repo.md): chốt phạm vi frontend và cập nhật `AGENTS.md`.
