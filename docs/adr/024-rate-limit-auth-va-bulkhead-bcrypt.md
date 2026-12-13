# ADR-024: Rate limit `/auth/*` trong bộ nhớ và bulkhead cho BCrypt

- **Trạng thái:** Accepted
- **Người phụ trách:** C
- **Mục PLAN:** ngoài danh sách PLAN pha 2; ứng với A5 trong `CHECKLIST.md`
- **Phụ thuộc:** không
- **Cờ:** `app.rate-limit.auth.enabled` (mặc định bật; đây là cấu hình bảo vệ, không phải cờ ablation)

## Bối cảnh

Đăng nhập và đăng ký chạy BCrypt, tốn CPU có chủ đích. Một đợt dồn đăng nhập (dò mật khẩu hoặc tải
đột biến) làm BCrypt chiếm hết CPU, kéo theo mọi endpoint khác chậm. Phase 1 không có giới hạn nào.

## Quyết định

- **Rate limit:** `AuthRateLimiter` dùng Bucket4j (token bucket) trong bộ nhớ, đếm theo IP và theo
  principal cho `/api/v1/auth/login`, `/auth/register`, `/auth/refresh-token`; filter `AuthRateLimitFilter`.
  Vượt ngưỡng trả 429 kèm `Retry-After`, body `ErrorResponse`. Ngưỡng nằm trong `app.rate-limit.auth.*`
  của `application.yml` (cửa sổ 60 s; login 20/IP, 10/principal). Map bucket giới hạn `max-buckets`
  và tự dọn mục hết hạn.
- **Bulkhead:** `BCryptPasswordHasher` giữ một `Semaphore` công bằng (`app.security.bcrypt.max-concurrency`,
  0 = số core), `tryAcquire` chờ tối đa 200 ms; hết slot thì ném exception domain, map sang 503 + `Retry-After`.
- 429 và 503 được ghi vào OpenAPI của các endpoint auth.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Bucket4j trong bộ nhớ + semaphore | Không thêm hạ tầng; đúng khi chạy một instance | Sai khi nhiều instance: giới hạn thực tế nhân theo số bản | Chọn cho một instance |
| Redis (Lua) dùng chung | Đúng khi nhiều instance | Thêm Redis làm điểm phụ thuộc | Hoãn, xem lại ở ADR-001 |
| Bảng PostgreSQL `INSERT ... ON CONFLICT` | Đúng khi nhiều instance, không thêm hạ tầng | Mỗi lần đăng nhập thêm một lần ghi DB | Hoãn, xem lại ở ADR-001 |
| Chỉ nginx `limit_req` | Chặn sớm ở biên | Không đếm theo principal; cần gateway | Bổ sung ở ADR-001, không thay thế |

## Hệ quả

- **Tốt:** một đợt dồn đăng nhập không làm nghẽn các endpoint khác; client nhận 429/503 rõ ràng.
- **Xấu / đánh đổi:** khi chạy N instance, mỗi IP thực tế được N lần ngưỡng. Sau proxy, IP lấy từ
  header chuyển tiếp, nên phải tin đúng proxy (A, ADR-001).
- **Việc kéo theo:** ADR-001 phải chọn lại kho đếm (Redis, PostgreSQL, hoặc nginx `limit_req` theo IP
  cộng bộ đếm principal trong app) trước khi chạy nhiều instance cho người dùng thật.

## Kiểm chứng

- `AuthResilienceE2eTest`: vượt ngưỡng principal khi login và register, vượt ngưỡng IP khi refresh
  đều trả 429 + `Retry-After`; login đồng thời khi bulkhead đầy trả 503 + `Retry-After` rồi hồi phục.
- `BCryptPasswordHasherTest.throwsServiceBusyWhenBulkheadSemaphoreIsFullAndRecoversAfterRelease`,
  `AuthControllerTest.loginReturns503WithRetryAfterWhenBulkheadOverloaded`, `AuthRateLimiterTest`,
  `AuthRateLimitFilterTest`.
- Chưa có số đo tải (p95 các endpoint khác khi bị dồn đăng nhập); có thể bổ sung vào notebook của C.
