# ADR-005: Snapshot và restore chép JSONB ngay trong DB

- **Trạng thái:** Proposed
- **Người phụ trách:** B
- **Mục PLAN:** 5 (tầng 3, P2)
- **Phụ thuộc:** ADR-016
- **Cờ:** `app.features.data.snapshot-db-copy` (mặc định `false`)

## Bối cảnh

Lưu phiên bản và restore chạy trong một transaction và giữ khóa `FOR UPDATE` trên dòng sơ đồ. Trước ADR này `data`
(tới 2 MB) đi DB → JVM → DB trong lúc giữ khóa: restore đọc sơ đồ, đọc snapshot đích, ghi bản sao lưu rồi ghi sơ đồ
(khoảng 4 lần chuyển 2 MB, kèm parse JSON). Thời gian giữ khóa tỉ lệ kích thước `data`, các yêu cầu cùng sơ đồ xếp hàng
sau nó. Mọi đường ghi phải tăng `version` vì ETag dựa vào nó (ADR-008).

## Quyết định

Đưa thao tác chép xuống `DiagramVersionRepository`, để domain chỉ nói "chụp" và "chép", không thấy JSON:

- `lockDiagram(id)` trả luôn `version` hiện tại (`select version ... for update`), nên không phải đọc sơ đồ để so
  `expectedVersion`.
- `snapshotCurrent(...)` tạo snapshot mới từ dữ liệu hiện tại của sơ đồ, trả thông tin tóm tắt (không có `data`).
- `copySnapshotIntoDiagram(...)` chép `data` của snapshot vào sơ đồ, `version = version + 1`, ghi người và thời điểm sửa.
- `DiagramVersionService` dùng `requireAccess` (không đọc `data`) thay cho `require`; `createVersion` chỉ đọc lại snapshot
  vừa tạo để trả `data` trong phản hồi, `restore` đọc sơ đồ một lần sau khi chép để trả phản hồi.

Cờ chọn cách thực hiện bên trong adapter (cùng kiểu cờ `readmodel.*` của ADR-026), domain không biết cờ:

- **Tắt (mặc định):** đọc `data` vào app rồi ghi lại như trước (entity `DiagramEntity`/`DiagramVersionEntity`).
- **Bật:** native SQL trong cùng transaction và cùng khóa:
  `INSERT INTO diagram_versions ... SELECT ... FROM diagrams ... RETURNING id, version_number` (số thứ tự =
  `max + 1` trong cùng câu lệnh, an toàn nhờ khóa dòng) và `UPDATE diagrams d SET data = v.data, version = d.version + 1, ...
  FROM diagram_versions v WHERE ...`. Số dòng ảnh hưởng khác 1 thì ném `NotFoundException`/`DiagramNotFoundException`
  và transaction rollback. Sau `UPDATE` gọi `entityManager.clear()` để Hibernate không giữ bản cũ.
- Khóa luôn lấy theo thứ tự `diagrams` rồi `diagram_versions` (chỉ INSERT snapshot, không khóa chéo) nên không deadlock.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Giữ đọc qua app | Đơn giản, độc lập DB | 4 lần chuyển 2 MB, khóa giữ lâu | Giữ làm đường mặc định để đo |
| `INSERT ... SELECT` / `UPDATE ... FROM` trong DB | Không chuyển `data` cho việc chép; khóa ngắn hơn | SQL native, khó đổi DB; phải quản persistence context | Chọn, sau cờ |
| Trigger PL/pgSQL tự snapshot khi UPDATE | Không sót đường ghi | Logic ẩn, khó test, đổi ngữ nghĩa mọi UPDATE | Loại |
| Dùng chung nội dung theo hash (copy-on-write) | Tiết kiệm dung lượng | Phức tạp, nhiều bảng | Không làm |

## Hệ quả

- Với payload lớn, `data` chỉ còn chuyển một lần (để trả phản hồi) thay vì bốn; việc chép nằm hoàn toàn trong PostgreSQL.
  Với payload nhỏ lợi ích có thể không đo được, vì vậy giữ cờ và đo trước khi chốt.
- Domain gọn hơn: `DiagramVersionService` không còn tính số thứ tự và không nắm `data`; `maxVersionNumber` và `save`
  vẫn còn trên repository (dùng ở đường cờ tắt và trong test) nhưng service không gọi nữa.
- `RestoreResult.backup` là `DiagramVersionSummary` (không có `data`), vì API chỉ trả phần tóm tắt của bản sao lưu.
- Rủi ro: câu SQL native lệch với entity khi đổi schema (có test hai chế độ so cùng kết quả); `clear()` làm các entity đang
  được quản lý trong transaction bị tách (hiện không có entity nào cần giữ).

## Kiểm chứng

Test tự động (đã chạy xanh): `SnapshotDbCopyFlagIntegrationTest` chạy cùng một kịch bản (chụp, sửa, sao lưu, restore) ở cả hai
chế độ trên PostgreSQL thật và khẳng định kết quả giống hệt (dữ liệu, version, số thứ tự và md5 `data` của các snapshot); snapshot
nguồn không đổi; `createdBy`/`note` null chạy được; sơ đồ không tồn tại và snapshot của sơ đồ khác báo đúng lỗi ở cả hai chế độ;
test đồng thời 20 lần lưu và 10 lần restore ở chế độ mặc định.

Còn thiếu: `notebooks/diagramio-data.ipynb` đo thời gian giữ khóa và p95 restore ở 200 KB và 2 MB, cờ tắt so với cờ bật;
20 restore/update song song, số version liên tục và không deadlock. Điều kiện đạt: p95 restore 2 MB giảm có ý nghĩa
(chưa đặt ngưỡng) và không lỗi. Chỉ chuyển sang `Accepted` sau khi có số đo; không đạt thì để cờ tắt và ghi lại kết quả.
