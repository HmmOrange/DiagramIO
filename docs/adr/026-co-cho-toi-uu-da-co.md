# ADR-026: Cờ ablation cho các mô hình đọc nhẹ đã có, mặc định bật

- **Trạng thái:** Proposed
- **Người phụ trách:** C
- **Mục PLAN:** ngoài danh sách PLAN pha 2; bổ sung cho ADR-016
- **Phụ thuộc:** ADR-016, ADR-025
- **Cờ:** `app.features.readmodel.access`, `app.features.readmodel.list`, `app.features.readmodel.versions` (mặc định `true`)

## Bối cảnh

Báo cáo hiệu năng cần đo ablation đầy đủ so với upstream DiagramIO (`35503aa`, cuối Phase 1). Notebook
chuyển từ so sánh theo commit sang so sánh theo cờ trên cùng một bản build. Ba tối ưu của ADR-025 đã chạy
trong code nhưng chưa tắt được:

| Tối ưu | Commit | Upstream đọc gì |
|---|---|---|
| Kiểm quyền bằng `findAccessInfo` | `11efffe` | `findById`: cả sơ đồ kèm `data` (tới 2 MB) |
| Danh sách sơ đồ bằng projection | `c4d682b` | Trang entity kèm `data`, rồi thêm một lượt truy vấn trang `(0, 1)` để đếm |
| Lịch sử phiên bản bằng projection | `e79b68f` | Snapshot kèm `data` |

ADR-016 quy định cờ mặc định tắt. Áp quy định đó cho ba tối ưu này sẽ âm thầm đưa app về cách đọc cũ,
trái `AGENTS.md` ("không đổi hành vi hiện có").

## Quyết định

1. **Tối ưu đã có trước ADR-016 thì cờ mặc định bật** (giữ hành vi hiện tại); `false` là cách đọc của upstream.
   Tối ưu mới làm từ nay vẫn theo ADR-016: mặc định tắt.
2. **Ba cờ** trong record `ReadModelProperties` (`app.features.readmodel.*`), đăng ký ở `DiagramConfig`
   (giữ `FeatureFlagsConfig` chỉ có `FeatureFlagsReporter` để không thành điểm đụng độ giữa A/B/C):

   | Cờ | Biến môi trường | Tắt thì |
   |---|---|---|
   | `access` | `APP_FEATURES_READMODEL_ACCESS` | `DiagramRepositoryAdapter.findAccessInfo` nạp cả sơ đồ qua `findById`, map qua `DiagramData.fromStorage`, rồi lấy `accessInfo()` |
   | `list` | `APP_FEATURES_READMODEL_LIST` | `findByOwnerId` / `findPublicDiagrams` dùng projection động với `DiagramEntity.class`, đếm bằng một lượt truy vấn `PageRequest.of(0, 1)` như upstream |
   | `versions` | `APP_FEATURES_READMODEL_VERSIONS` | `DiagramVersionRepositoryAdapter.findSummaries` dùng projection động với `DiagramVersionEntity.class` rồi bỏ `data` |

3. **Chỉ rẽ nhánh trong adapter** (`infrastructure`) và dùng **dynamic projection (`Class<T>`)** trên JPA repository thay vì nhân đôi method `findFull*`; domain, controller, `DiagramMapper` và hợp đồng API không đổi. Adapter bắt buộc nhận bean `ReadModelProperties` (không fallback) để thiếu cấu hình thì báo lỗi ngay lúc khởi động, tránh lệch ngầm với dòng log của `FeatureFlagsReporter`.
4. **Khai báo tường minh cả ba cờ trong `application.yml` và đồng bộ `bench_meta.py`.**
   `FeatureFlagsReporter` luôn in đủ ba cờ; `bench_meta.py` khai báo `DEFAULT_ON_FLAGS` (mốc nền pha 2) và `UPSTREAM_FLAGS` (mốc đo ablation từ upstream) làm mặc định cho `check_flags`, nên notebook pha 2 không cần lặp lại ba cờ `readmodel.*` mà vẫn phát hiện được khi một cờ nền bị tắt nhầm.
5. **Không tách được bằng cờ** (đã đổi hợp đồng API hoặc là sửa lỗi đúng đắn), nên vẫn giữ khi tắt cờ:
   - thứ tự cố định `updated_at DESC, id ASC` của danh sách (upstream không có `ORDER BY`);
   - phân trang lịch sử phiên bản, mặc định 50 bản (upstream trả tất cả).

   Báo cáo phải ghi rõ: C0 là "cách đọc của upstream", không phải upstream y nguyên.
6. **Index V4 không có cờ trong app.** Notebook tắt nó bằng SQL trên DB đo (xóa `idx_diagrams_owner_updated`,
   tạo lại `idx_diagrams_owner(owner_id)`). Hibernate `validate` không kiểm index nên app vẫn chạy.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Cờ mặc định bật, tắt = đọc như upstream, rẽ nhánh trong adapter bằng dynamic projection | Không đổi hành vi; đo trên cùng bản build; domain sạch; không nhân đôi method JPA | Giữ tham số `Class<T>` và nhánh `if` tới khi gỡ cờ | Chọn |
| Cờ mặc định tắt đúng như ADR-016 | Một quy ước duy nhất | Âm thầm làm chậm app ở mọi môi trường không đặt cờ | Loại |
| Đo theo commit (jar upstream so với jar hiện tại) | Không cần sửa code | Lẫn mọi thay đổi khác giữa hai commit; nhóm đã bỏ cách này | Loại |
| Một cờ chung cho cả ba tối ưu | Ít cấu hình | Không tách được đóng góp của từng tối ưu | Loại |
| Tắt `versions` thì nạp toàn bộ lịch sử như upstream | Giống upstream hơn | Trộn tác động của phân trang (hợp đồng API) vào cờ | Loại |

## Hệ quả

- **Tốt:**
  - Đo được đóng góp riêng của từng tối ưu so với cách đọc upstream, trên cùng một image.
  - Mặc định không có gì thay đổi.
- **Xấu / đánh đổi:**
  - Hai đường đọc phải giữ cùng kết quả; integration test khóa điều này.
  - Hai thay đổi ở điểm 5 không đo tách được.
  - Nhánh `if (!readModel.*)` và tham số `Class<T>` cần gỡ khi kết thúc đo (ADR-016, điểm 11).
- **Việc kéo theo:**
  - B: thư mục `infrastructure/diagram` và `infrastructure/version` có thêm nhánh cờ; thay đổi của B ở ADR-003/004/005 cần giữ nhánh này.
  - Notebook: ma trận C0 (ba cờ `false` cộng index V4 tắt bằng SQL), C0 + từng tối ưu, và ALL.

## Kiểm chứng

- **Giả thuyết:** tắt cờ chỉ đổi cách đọc (truy vấn, lượng dữ liệu), không đổi kết quả trả về.
- **Kết quả (Windows 11, JDK 21.0.3; máy không có Docker):**

  | Kiểm tra | Kết quả |
  |---|---|
  | `DiagramRepositoryAdapterReadModelTest` (mock + `DiagramConfig`): bật chỉ đọc projection (`DiagramSummaryRow`); tắt nạp `DiagramEntity` (trang + lượt đếm `(0, 1)`), giữ bộ lọc type/title; kết quả bật = tắt; cờ này không ảnh hưởng cờ kia; bind qua `DiagramConfig` | 9/9 đạt |
  | `DiagramVersionRepositoryAdapterReadModelTest` (mock): bật chỉ đọc `DiagramVersionSummaryRow`; tắt nạp `DiagramVersionEntity` nhưng giữ trang; kết quả bật = tắt | 3/3 đạt |
  | `FeatureFlagsReporterTest`: dòng log có đủ ba cờ `readmodel` từ `application.yml` | 7/7 đạt |
  | `python notebooks/tools/bench_meta.py --selftest`: `DEFAULT_ON_FLAGS` / `UPSTREAM_FLAGS` và phát hiện cờ nền bị tắt nhầm | `SELFTEST OK` |
  | `ArchitectureTest` | 4/4 đạt |
  | `ReadModelFlagsIntegrationTest` (PostgreSQL thật): danh sách owner với mọi tổ hợp lọc và trang, danh sách công khai, `findAccessInfo` (kể cả id không tồn tại), lịch sử phiên bản: bật = tắt | Bị bỏ qua vì máy không có Docker; **chờ CI** |
  | Toàn bộ `./mvnw test` | 279 test: không có failure; 8 lớp E2E lỗi khởi tạo vì thiếu Docker (đã lỗi như vậy từ trước) |

- **Còn thiếu để Accepted:** `ReadModelFlagsIntegrationTest` và E2E chạy xanh trên CI.
