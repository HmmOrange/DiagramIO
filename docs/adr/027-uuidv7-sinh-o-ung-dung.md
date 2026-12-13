# ADR-027: Id UUIDv7 do ứng dụng sinh

- **Trạng thái:** Accepted
- **Người phụ trách:** Cả nhóm
- **Mục PLAN:** ngoài danh sách PLAN pha 2
- **Phụ thuộc:** ADR-003 (index), ADR-025 (mô hình đọc nhẹ)

## Bối cảnh

Khóa chính của năm bảng (`users`, `diagrams`, `diagram_shares`, `diagram_versions`, `refresh_tokens`) là UUIDv4.
UUIDv4 ngẫu nhiên hoàn toàn nên mỗi lần `INSERT` rơi vào một vị trí bất kỳ của B-tree khóa chính: tách trang,
cache index kém hiệu quả. Id cũng được sinh ở hai nơi khác nhau:

| Bảng | Nơi sinh trước ADR này |
|---|---|
| `users`, `refresh_tokens`, `diagram_shares`, `diagram_versions` | Ứng dụng, bằng `UUID.randomUUID()` (v4) |
| `diagrams` | Hibernate, `@GeneratedValue(strategy = GenerationType.UUID)` (v4) |

Cột có thêm `DEFAULT gen_random_uuid()` trong V1/V3 nhưng ứng dụng luôn truyền id nên default không bao giờ chạy.
PostgreSQL 15 (image của compose) chưa có `uuidv7()` (từ PG 18), nên sinh ở DB phải thêm extension hoặc hàm tự viết.

## Quyết định

1. **Mọi id do ứng dụng sinh, dạng UUIDv7** (RFC 9562: 48 bit thời gian theo mili giây ở đầu), nên id sinh sau
   luôn lớn hơn id sinh trước và `INSERT` đi vào cuối chỉ mục khóa chính.
2. **Cổng `domain.IdGenerator`** (`UUID next()`), cài đặt `infrastructure.UuidV7IdGenerator` bằng
   `com.github.f4b6a3:uuid-creator` (`UuidCreator.getTimeOrderedEpoch()`). Các service nhận cổng này qua
   constructor để domain vẫn thuần Java và test chèn được id cố định.
3. **`diagrams` thêm `DiagramRepository.insert()`** bên cạnh `save()`. Khi id đã có sẵn và `@Version` luôn khác null
   (domain đặt version 1), Spring Data chọn `merge` (thêm một `SELECT`, và có thể báo xung đột phiên bản cho dòng chưa
   tồn tại), còn Hibernate từ chối `persist` vì coi entity là detached. `DiagramEntity` implement `Persistable`:
   `markNew()` tạm bỏ version để Hibernate coi là mới, `@PrePersist` đặt lại đúng version domain. `save()` giữ nguyên
   là đường cập nhật có kiểm tra version.
4. **V6 bỏ `DEFAULT gen_random_uuid()`** ở cả năm bảng để `INSERT` thiếu id báo lỗi thay vì âm thầm thêm UUIDv4.
5. **Không backfill.** Dòng cũ giữ id v4. Không có chỗ nào được giả định id tăng theo thời gian; thứ tự danh sách
   vẫn theo `updated_at DESC, id ASC` (ADR-025).

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| UUIDv7 sinh ở ứng dụng bằng `uuid-creator` | Đúng RFC, đơn điệu trong cùng mili giây, không phụ thuộc PG 18 | Thêm một dependency | Chọn |
| UUIDv7 tự viết (~15 dòng) | Không thêm dependency | Không đảm bảo thứ tự trong cùng mili giây; tự chịu trách nhiệm đúng RFC | Loại |
| UUIDv7 sinh ở DB (hàm SQL hoặc PG 18 `uuidv7()`) | Không đổi code ứng dụng | Cần PG 18 hoặc hàm tự viết; phải `INSERT ... RETURNING` để biết id | Loại |
| Giữ UUIDv4 | Không đổi gì | Chèn ngẫu nhiên vào B-tree | Loại |
| `diagrams` giữ `save()` duy nhất, bỏ `@Version` khi chèn bằng cách đặt version null ở domain | Không thêm phương thức cổng | Domain phải biết chi tiết Hibernate; version khởi tạo thành 0 phá hợp đồng API (bắt đầu từ 1) | Loại |

## Hệ quả

- **Tốt:**
  - `INSERT` vào cuối chỉ mục khóa chính, ít tách trang hơn.
  - Một nơi sinh id duy nhất, test dùng được id cố định.
- **Xấu / đánh đổi:**
  - Id lộ thời điểm tạo (mili giây) và dễ đoán hơn v4. Quyền truy cập không dựa vào id: link chia sẻ dùng
    `share_token` riêng, refresh token lưu băm.
  - Chỉ mục khóa chính là hỗn hợp v4 (dòng cũ) và v7 (dòng mới) cho tới khi dữ liệu cũ bị xóa.
  - `DiagramEntity` có thêm trạng thái `@Transient` để chọn `persist`.
- **Việc kéo theo:** mã mới thêm sơ đồ phải gọi `insert()`, không dùng `save()`; script nạp dữ liệu phải tự truyền id
  (notebook `readperf` đã làm vậy).

## Kiểm chứng

- **Giả thuyết:** đổi nơi và dạng sinh id không đổi hành vi API; id mới là UUIDv7; thêm sơ đồ không thêm `SELECT`.
- **Kết quả (Linux, JDK 21, Docker, PostgreSQL 15 qua Testcontainers):**

  | Kiểm tra | Kết quả |
  |---|---|
  | `UuidV7IdGeneratorTest`: version 7, variant RFC, 48 bit đầu là thời gian hiện tại, 10 000 id duy nhất và đã sắp xếp | đạt |
  | `JpaRepositoriesIntegrationTest`: `insert` giữ id và version 1, `insert` trùng id báo lỗi và không ghi đè, cột `id` không còn default DB | đạt |
  | Service test: id do `IdGenerator` cấp (user, share, version, diagram); `createDiagram` gọi `insert`, không gọi `save` | đạt |
  | `ArchitectureTest` | đạt |
  | Toàn bộ `mvn test` (kể cả E2E, integration và `ReadModelFlagsIntegrationTest`) | không có failure |

- **Chưa đo:** hiệu năng ghi trước/sau (notebook `putload`).
