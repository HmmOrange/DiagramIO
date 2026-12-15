# ADR-013: CORS allowlist

- **Trạng thái:** Accepted
- **Người phụ trách:** A
- **Mục PLAN:** 13 (tầng 1, P1)
- **Phụ thuộc:** ADR-017
- **Cờ:** Không có. Danh sách origin là cấu hình bảo mật, không phải tối ưu cần đo ablation.

## Bối cảnh

Frontend và API được phục vụ cùng origin qua gateway (ADR-021). Khi dev, Vite proxy `/api`:
trình duyệt thấy một origin, nhưng proxy rút gọn của Vite bật `changeOrigin`, nên app nhận `Host`
của backend kèm `Origin` của Vite và coi đó là request khác origin. Backend trước đây chưa cấu hình CORS: trình duyệt chặn
gọi từ origin khác, nhưng nếu sau này cần frontend ở domain riêng thì không có chỗ khai báo,
và dễ bị "sửa nhanh" bằng `*`. Token đi trong header `Authorization` hoặc `X-Share-Token`,
không dùng cookie.

## Quyết định

1. [SecurityConfig](../../src/main/java/com/diagramio/config/SecurityConfig.java) bật
   `http.cors()` với một `CorsConfigurationSource` cho `/api/v1/**`. `CorsFilter` của Spring
   Security chạy trước các filter xác thực, nên preflight `OPTIONS` không cần token và không
   tính vào giới hạn đăng nhập.
2. Danh sách lấy từ `app.cors.allowed-origins` (env `APP_CORS_ALLOWED_ORIGINS`, phân tách bằng
   dấu phẩy). Mặc định rỗng, nên prod chỉ phục vụ cùng origin. Profile `dev` cho phép cổng
   Vite `5173` (`npm run dev`) và `4173` (Playwright), với cả `localhost` lẫn `127.0.0.1`.
3. Không chấp nhận `*`: app dừng khởi động nếu danh sách chứa `*`.
4. Chỉ cho phép phương thức `GET, POST, PUT, PATCH, DELETE`; header `Authorization`,
   `Content-Type`, `X-Share-Token`, `If-None-Match`; lộ `Retry-After`, `ETag`.
   `allowCredentials=false`, preflight cache 1 giờ.
5. Origin ngoài danh sách nhận `403` cho cả preflight lẫn request thật, không có header
   `Access-Control-Allow-*`. Request cùng origin (Origin khớp Host sau `X-Forwarded-*`) không bị
   coi là CORS.

## Phương án đã cân nhắc

| Phương án | Đánh đổi |
|---|---|
| Không cấu hình CORS | Chặn mặc định, nhưng preflight tới endpoint cần đăng nhập trả 401 và không có chỗ mở có kiểm soát |
| `@CrossOrigin` / `WebMvcConfigurer.addCorsMappings` | Chạy sau Spring Security, preflight bị filter xác thực chặn trước |
| Cho phép `*` | Đơn giản nhưng mở API cho mọi trang web, trái nguyên tắc allowlist |
| CORS ở Nginx | Bỏ sót khi gọi thẳng app; phải lặp cấu hình ở hai nơi |

## Hệ quả

- Lỗi 403 của CORS là text `Invalid CORS request` của Spring, không theo khung `ErrorResponse`.
  Trình duyệt không cho origin lạ đọc body nên không ảnh hưởng client hợp lệ.
- Thêm header tùy biến mới cho client (ví dụ của ADR-008) thì phải thêm vào danh sách header.
- Frontend ở domain khác chỉ cần đặt `APP_CORS_ALLOWED_ORIGINS` cho app, không sửa code. Compose không
  truyền biến này mặc định: một biến rỗng vẫn ghi đè `application-dev.yml` và làm allowlist dev thành rỗng
  (lỗi này từng làm test Playwright với Compose trên CI nhận 403).

## Kiểm chứng

[CorsConfigTest](../../src/test/java/com/diagramio/config/CorsConfigTest.java) (MockMvc, không cần DB)
và [CorsE2eTest](../../src/test/java/com/diagramio/e2e/CorsE2eTest.java) (HTTP thật, Testcontainers)
kiểm: preflight từ origin hợp lệ trả 200 không cần token; origin lạ và header ngoài danh sách
trả 403; request cùng origin không bị chặn; `*` bị từ chối khi khởi động.
[HealthControllerTest](../../src/test/java/com/diagramio/api/HealthControllerTest.java) kiểm mặc định
không có allowlist thì chặn origin khác.
[DevCorsConfigTest](../../src/test/java/com/diagramio/config/DevCorsConfigTest.java) kiểm profile `dev`
cho các origin Vite đi qua; thiếu cổng 4173 từng làm test Playwright với Compose trên CI nhận 403.

Ngày 13/12/2026, JDK 21, Spring Boot 3.4.5 trên Windows: `CorsConfigTest` 7/7,
`HealthControllerTest` 6/6, `ArchitectureTest` 4/4. Toàn bộ `./mvnw test`: 297 test, 0 lỗi
ngoài 12 lớp E2E không chạy được vì máy đo không có Docker (gồm `CorsE2eTest`).

[CI sau PR #5](https://github.com/HmmOrange/DiagramIO/actions/runs/49135166379) đạt 7/7
`CorsE2eTest`, 7/7 `CorsConfigTest`, 3/3 `DevCorsConfigTest` và Playwright với Compose.

Ngày 14/12/2026, [phép đo](../../notebooks/tools/deploy_checks.py) của notebook qua
Nginx 1.30.9 và JAR dev trên loopback đạt 6/6 trường hợp. Hai preflight không có token
từ `http://127.0.0.1:4173` trả 200, đúng origin, method và header, không cho credentials.
Origin lạ, header lạ và TRACE đều trả 403, không trả `Access-Control-Allow-Origin`.
GET cùng origin trả 200. File Compose A đặt riêng origin thử nghiệm, prod giữ danh sách rỗng.
