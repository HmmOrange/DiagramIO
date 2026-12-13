# ADR-016: Quy ước cờ `app.features.*` để đo ablation trên cùng một bản build

- **Trạng thái:** Accepted
- **Người phụ trách:** C
- **Mục PLAN:** 16 (tầng 2, P1)
- **Phụ thuộc:** ADR-017
- **Cờ:** không có (ADR này định nghĩa quy ước cho cờ của các ADR khác)

## Bối cảnh

Các tối ưu P2 trong PLAN (ETag ADR-008, cache ADR-006, chép JSONB trong DB ADR-005, gzip ADR-009...)
chỉ được giữ lại nếu số đo chứng minh có lợi. Muốn biết mỗi tối ưu đóng góp bao nhiêu thì phải đo
**cùng một bản build**, chỉ khác đúng một công tắc (ablation). Nếu so hai commit khác nhau, mọi thay đổi
khác giữa hai commit cũng lẫn vào kết quả.

Ràng buộc từ PLAN và code hiện tại:

- Ba người làm độc lập, nên **không có lớp cờ trung tâm** mà ai cũng phải sửa.
- Code đã có khuôn cấu hình: record `@ConfigurationProperties` có `@DefaultValue` trong `infrastructure`,
  bật bằng `@EnableConfigurationProperties` ở `config` (vd. `AuthRateLimitProperties`).
- `docker-compose.yml` chỉ truyền vài biến cố định vào container. Notebook có thể *tưởng* đã bật cờ
  trong khi app không nhận được, và khi đó số đo bị gán nhầm cấu hình.
- brownfox2k6 rẽ nhánh `if (featureFlags.x())` ngay trong domain service, khiến nghiệp vụ dính vào
  cấu hình thí nghiệm.

## Quyết định

1. **Tên cờ:** `app.features.<vùng>.<tên>`.
   - Bật/tắt dùng boolean: `app.features.etag.enabled`.
   - Nhiều chế độ dùng enum có giá trị `off`: `app.features.cache.mode=off|caffeine|redis`.
   - Nên đặt tên không có dấu `-`. Spring bỏ `-` khi ánh xạ biến môi trường, nên
     `app.features.data.snapshot-db-copy` phải đặt bằng `APP_FEATURES_DATA_SNAPSHOTDBCOPY`.
     Dùng `python notebooks/tools/bench_meta.py env <cờ>=<giá trị>` để in đúng tên biến.
2. **Mặc định tắt.** Không đặt cờ nào thì app chạy đúng hành vi trước tối ưu; đây là cấu hình mốc C0.
3. **Chỉ đổi bằng biến môi trường, rồi khởi động lại.** Không đổi lúc đang chạy, để mỗi lượt đo ứng
   với đúng một cấu hình.
4. **Mỗi người tự khai báo cờ của mình** bằng một record `@ConfigurationProperties(prefix = "app.features.<vùng>")`
   có `@DefaultValue("false")` (hoặc `"off"`), theo khuôn `AuthRateLimitProperties`. Không có lớp cờ chung.
5. **Không rẽ nhánh theo cờ trong `domain`.** Chọn nhánh ở:
   - `config`: chọn hoặc bọc bean bằng `@ConditionalOnProperty` hoặc factory method
     (vd. chỉ bọc `CachingDiagramRepository` khi `app.features.cache.mode` khác `off`);
   - `api` hoặc `infrastructure`: vd. ETag ở controller, câu SQL khác nhau trong adapter.
6. **App tự báo cờ đang có hiệu lực.** `FeatureFlagsReporter` (đăng ký trong `FeatureFlagsConfig`) ghi
   một dòng log khi app sẵn sàng:
   `Feature flags (app.features): {"etag.enabled":"true"}`. `{}` nghĩa là mọi cờ ở mặc định.
   Reporter liệt kê mọi khóa dưới `app.features`, nên không ai phải đăng ký cờ vào đó. Một cờ đặt ở
   nhiều nguồn chỉ lấy giá trị của nguồn ưu tiên cao nhất.
7. **Notebook không tin cấu hình nó định đặt** mà đọc lại từ dòng log, dùng `notebooks/tools/bench_meta.py`:
   - `env_for(flags)`: biến môi trường cần truyền vào app.
   - `flags_from_log(log)` rồi `check_flags(expected, actual)`: lệch thì dừng, không đo.
   - `run_meta(...)` và `save_run_meta(...)`: ghi `results/<cấu hình>/meta.json` (commit, working tree có sửa dở không, máy, cờ thật).
   - Chạy xong thì `bench_meta.py stamp <notebook> results/*/meta.json` gộp vào `metadata.diagramio.runs` của notebook.
     Không ghi metadata từ bên trong notebook đang mở, vì Jupyter sẽ ghi đè khi lưu.
8. **Cách đo ablation:**
   - Cùng image cho mọi cấu hình; mỗi cấu hình khởi động lại app, có warm-up, lặp ít nhất 3 lần.
   - Ma trận gồm C0 (tắt hết), C0 + từng cờ, rồi bật cộng dồn. Ghi rõ so cấu hình nào với cấu hình nào.
9. **Cờ đo đạc khác cấu hình bảo vệ.** Công tắc bảo vệ mặc định bật như `app.rate-limit.auth.enabled`
   không đặt dưới `app.features`.
10. **Test cả hai nhánh.** Mỗi cờ có test khi bật và khi tắt (vd. `@SpringBootTest(properties = "app.features.etag.enabled=true")`).
    Kết quả nghiệp vụ (status, body) phải như nhau; chỉ hiệu năng được khác.
11. **Vòng đời.** Trong pha 2, mặc định luôn tắt. Khi ADR của một tối ưu chuyển `Accepted`, file deploy
    (`.env` hoặc profile prod, phần của A) bật cờ đó. Cuối pha quyết định xóa cờ hay giữ làm kill switch.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Quy ước + record cấu hình riêng mỗi người + reporter đọc theo tiền tố | Không ai chờ ai; không thêm thư viện; app tự báo cấu hình thật | Mỗi người tự viết record cờ | Chọn |
| Một lớp `FeatureFlags` trung tâm (như brownfox2k6) | Một chỗ xem mọi cờ | Ba người cùng sửa một file; domain dễ phụ thuộc vào cờ | Loại |
| Thư viện Togglz / Unleash / OpenFeature | Đổi cờ lúc chạy, có giao diện | Thêm phụ thuộc; đổi lúc chạy làm bẩn lượt đo; quá mức cần cho thí nghiệm | Loại |
| Rẽ nhánh trong domain service | Dễ thấy luồng nào đang chạy | Nghiệp vụ dính cấu hình thí nghiệm; khó gỡ cờ về sau | Loại |
| So hai commit (trước/sau tối ưu) thay vì dùng cờ | Không cần cờ | Mọi thay đổi khác giữa hai commit lẫn vào số đo | Loại |
| Notebook chỉ ghi cờ nó định đặt | Đơn giản | Không phát hiện được khi env không tới container | Loại, thay bằng đọc lại từ log |

## Hệ quả

- **Tốt:**
  - Mỗi số đo gắn với cấu hình thật của app và commit cụ thể.
  - Domain không đổi, `ArchitectureTest` không bị ảnh hưởng.
  - Thêm cờ mới không phải sửa code của người khác.
- **Xấu / đánh đổi:**
  - Mỗi cấu hình phải khởi động lại app.
  - Cờ tồn tại lâu làm code có hai nhánh cần bảo trì, nên phải dọn ở cuối pha (điểm 11).
  - Reporter chỉ thấy khóa được đặt tường minh. Cờ chỉ có `@DefaultValue` không hiện trong log, và
    điều này đúng với quy ước "không có = tắt".
- **Việc kéo theo:**
  - A, B: truyền cờ vào container trong `docker-compose.<tên>.yml` của mình; dùng `bench_meta.py` trong notebook.
  - C: khi làm ADR-015 có thể đưa thêm danh sách cờ ra `/actuator/info`.
  - Chưa chạy E2E với mọi cờ cùng bật trong CI; xem lại khi đã có từ 2 cờ trở lên.

## Kiểm chứng

- **Giả thuyết:** app báo đúng cờ đang có hiệu lực, kể cả khi cờ đến từ biến môi trường hoặc tên có
  dấu `-`; notebook phát hiện được khi cấu hình app lệch với cấu hình muốn đo.
- **Kết quả (Windows 11, JDK 21.0.3, Python 3.10.11):**

  | Kiểm tra | Kết quả |
  |---|---|
  | `FeatureFlagsReporterTest`: không cờ nào thì log `{}`; chỉ lấy khóa dưới `app.features`; biến môi trường thắng yml; `APP_FEATURES_DATA_SNAPSHOTDBCOPY` và `snapshot-db-copy` là cùng một cờ; giải placeholder; JSON sắp theo tên | 6/6 đạt |
  | `FeatureFlagsReporterTest.springBootApplicationLogsFlagsWhenReady`: một Spring Boot context thật với `--app.features.etag.enabled=true` in đúng dòng log khi sẵn sàng | Đạt |
  | `ArchitectureTest` sau khi thêm `FeatureFlagsConfig` | 4/4 đạt |
  | `python notebooks/tools/bench_meta.py --selftest`: đổi tên cờ ra biến môi trường, đọc lần khởi động cuối, báo lệch khi quên truyền env / còn sót cờ / sai chế độ, `stamp` không nhân đôi lượt đo | `SELFTEST OK` |
  | Dòng log thật do Spring in ra ở test trên, đưa qua `bench_meta.flags_from_log` và `check_flags` | Đọc được `{"etag.enabled": "true"}`, khớp |

- **Chưa kiểm:** chạy app đầy đủ (cần PostgreSQL) trong Docker Compose với cờ truyền qua `environment`.
  Máy kiểm không có Docker. Việc này sẽ kiểm cùng lượt đo đầu tiên của ADR-008.
