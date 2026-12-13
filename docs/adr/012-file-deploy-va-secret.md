# ADR-012: File deploy và quản lý secret

- **Trạng thái:** Accepted
- **Người phụ trách:** A
- **Mục PLAN:** 12 (tầng 1, P0)
- **Phụ thuộc:** ADR-017
- **Cờ:** Không có. Đây là cấu hình triển khai bắt buộc.

## Bối cảnh

Compose cũ dùng chung tài khoản quản trị PostgreSQL cho ứng dụng và Flyway, có mật khẩu mặc định,
mở cả hai cổng ra host và cố định tên container. V2 tạo một tài khoản có thông tin đăng nhập công khai.
Vì sơ đồ tham chiếu đến người dùng với `ON DELETE CASCADE`, xóa tài khoản này có thể xóa cả dữ liệu cũ.

## Quyết định

1. [Compose](../../docker-compose.yml) yêu cầu bốn biến bí mật trong [.env.example](../../.env.example).
   PostgreSQL và ứng dụng dùng mạng riêng theo tên project. Bản dev chỉ bind các cổng vào `127.0.0.1`.
   Gateway thuộc ADR-001. Có thể tạo nhiều replica app trong cấu hình cơ sở.
2. Sau khi PostgreSQL sẵn sàng, `db-init` chạy [roles.sql](../../deploy/db/roles.sql) trong một transaction.
   Script kiểm tra mật khẩu DB riêng biệt, tạo các role còn thiếu và chuyển quyền sở hữu bảng từ quản trị viên cũ.
   Container `migrate` dùng Flyway 10.20.1 với role `diagramio_migrator`.
   [Callback](../../deploy/db/callbacks/afterMigrate.sql) cấp cho `diagramio_app` bốn quyền DML trên
   năm bảng nghiệp vụ. App chỉ khởi động sau khi migration thành công và Hibernate kiểm tra schema.
3. [V5](../../src/main/resources/db/migration/V5__disable_sample_user.sql) thay hash của UUID mẫu bằng
   dấu khóa và thu hồi refresh token. Bản ghi người dùng, sơ đồ và khóa ngoại được giữ để bảo toàn dữ liệu.
   Dev đăng ký tài khoản mới qua API. Access token cũ hết hạn theo TTL hiện tại.
4. Hai profile `dev` và `prod` dùng Flyway bên ngoài. Dev hỗ trợ đọc `.env` bằng Spring Config.
   Prod tắt springdoc. Các test và notebook chạy JAR với cấu hình datasource riêng vẫn dùng Flyway nhúng
   khi chạy với profile mặc định. JAR bỏ thư viện dotenv.
5. Image ghim digest. App chạy UID 10001, giới hạn 1 CPU và 768 MiB, đặt trần heap 70%.
   Các container app, db-init và migrate dùng root filesystem chỉ đọc, tmpfs cho `/tmp`, bỏ Linux
   capabilities và chặn nâng quyền. PostgreSQL lưu dữ liệu trong volume riêng.
6. [CI](../../.github/workflows/ci.yml) quét lịch sử Git bằng Gitleaks và image app bằng Trivy.
   CI thất bại nếu Gitleaks phát hiện dấu hiệu lộ secret hoặc không hoàn tất được lần quét.
   Gitleaks che giá trị secret trong log.
   Hai ngoại lệ Gitleaks trỏ tới đúng hai dòng khóa giả trong lịch sử unit test.
   Trivy chỉ cảnh báo về lỗ hổng CRITICAL đã có bản vá. Nếu Trivy gặp lỗi hoặc không xuất được
   image để quét, GitHub Actions cảnh báo riêng. Các cảnh báo này không chặn CI.
   Build, test và kiểm tra triển khai vẫn phải đạt.

## Phương án đã cân nhắc

| Phương án | Hệ quả | Lựa chọn |
|---|---|---|
| Cấu hình cả hai kết nối trong Spring Boot | Mọi replica giữ cả mật khẩu có quyền DDL | Loại |
| Container Flyway chạy một lần | Có thêm bước khởi động, tách được mật khẩu DDL khỏi app | Chọn |
| Tạo role qua `docker-entrypoint-initdb.d` | Chỉ chạy lúc khởi tạo volume trống | Loại |
| Chạy `db-init` trước Flyway | Hỗ trợ cả volume cũ và chạy lại sau lỗi | Chọn |

## Hệ quả

- Khi thêm bảng cần cập nhật quyền trong callback. Mỗi lần nâng phiên bản Flyway cần đối chiếu với Maven.
- Volume cũ cần đúng tài khoản quản trị ban đầu. Đổi mật khẩu bằng `\password` trong PostgreSQL,
  cập nhật biến môi trường rồi khởi động lại các service liên quan. Xem [cách chạy](../../README.md#5-cách-chạy).
- File Compose bổ sung mở cổng dev trên loopback. Khi dùng IDE, chạy migration trước khi chạy app.
- Dự án giữ Spring Boot 3.4.5 và JUnit 5 để tương thích với phần Actuator của ADR-015.
  Nhóm cần xem cảnh báo Trivy trước khi triển khai, kể cả khi CI đạt.

## Kiểm chứng

Ngày 13/12/2026, Windows, JDK 21, PostgreSQL 15.15 và Flyway 10.20.1, trên thay đổi từ `4b07a54`.

| Kiểm tra | Kết quả tại máy phát triển |
|---|---|
| Compose CLI `config` cho prod và dev, lần lượt bỏ trống từng secret | Prod không publish cổng, dev chỉ bind loopback, cả bốn trường hợp thiếu secret đều bị từ chối |
| Cài mới, nâng V3 và V4 có sẵn sơ đồ và refresh token mẫu, chạy lại init và migrate | Lên V5, giữ sơ đồ cũ, thu hồi token mẫu, đăng nhập mẫu trả 401 |
| Kết nối trực tiếp bằng role app | Tạo bảng, xóa bảng và đọc lịch sử Flyway đều bị từ chối |
| Chạy JAR với dev và prod, đăng ký, đăng nhập, tạo sơ đồ | HTTP 201, 200, 201. Dev xuất OpenAPI khớp bản trong repo. Prod trả 401 cho yêu cầu OpenAPI ẩn danh |
| Maven `verify` loại nhóm E2E cần Docker | 243 đạt, 29 bỏ qua do thiếu Docker. JAR đã kiểm tra không chứa dotenv |
| Gitleaks 8.30.1 và actionlint | Quét 89 commit sau khi xác nhận hai ngoại lệ. Workflow hợp lệ |

Tại [`aea37cc`](https://github.com/HmmOrange/DiagramIO/actions/runs/49106764010), CI đã xác nhận
526 test backend, Playwright, healthcheck và quyền của app trong Compose. Trivy chặn image do
11 phát hiện CRITICAL thuộc Tomcat, Spring Security và Spring MVC.

Trước khi quay lại 3.4.5, nhóm đã thử Spring Boot 4.0.10 và JUnit 6. Trên PostgreSQL 15.20,
bản mới đọc được sơ đồ và xác thực được access token do bản cũ phát hành.
Refresh token cũ xoay được đúng một lần.
Khi chạy lại JAR cũ, ứng dụng đọc được sơ đồ đã sửa và chấp nhận access token do bản mới cấp.
Có thể quay lại image cũ với cùng schema V5 và khóa JWT.

Với Spring Boot 4, [CI tại `8278338`](https://github.com/HmmOrange/DiagramIO/actions/runs/49108104871)
đạt cả bốn job. Cả 528 test backend, 7 test frontend và 3 kịch bản Playwright đều đạt.
Compose khởi động thành công với cấu hình production và quyền DB của app đúng như thiết kế.
Gitleaks qua kiểm tra lịch sử Git. Trivy ghi nhận 0 lỗ hổng CRITICAL đã có bản vá
trên cả Alpine và `app.jar` theo cấu hình quét của CI.

Sau khi quay lại Spring Boot 3.4.5, kiểm tra JAR trên PostgreSQL 15.20 tại máy phát triển
cho thấy `/actuator/prometheus` trả 200 ở cổng quản trị và 401 ở cổng ứng dụng khi chưa đăng nhập.
OpenAPI xuất từ JAR khớp với `docs/openapi.yaml`. Chưa quét lại image cho bản này.
