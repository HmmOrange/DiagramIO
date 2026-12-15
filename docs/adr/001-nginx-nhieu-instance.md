# ADR-001: Nginx gateway trước nhiều instance app

- **Trạng thái:** Accepted
- **Người phụ trách:** A
- **Mục PLAN:** 1 (tầng 3, P1)
- **Phụ thuộc:** ADR-012, ADR-011, ADR-013, ADR-015
- **Cờ:** Không có. Số replica đổi bằng `--scale app=N`, không cần cờ trong app.

## Bối cảnh

Compose prod sau ADR-012 không mở cổng nào của app, nên chưa có đường vào public. App đã stateless
(JWT), có thể chạy nhiều bản, nhưng cần một điểm vào chia tải và che các replica. Rate limit Bucket4j
(ADR-024) nằm trong bộ nhớ từng instance, nên chạy N bản thì giới hạn thực tế bị nhân N.
App dùng `forward-headers-strategy: framework`, tức tin `X-Forwarded-*` của bất kỳ ai gọi tới nó.

## Quyết định

1. Service `gateway` (Nginx 1.30.9, non-root, read-only) nằm trong
   [docker-compose.yml](../../docker-compose.yml) và là cổng public duy nhất (`GATEWAY_PORT`, mặc định
   `80`). Mở rộng bằng `docker compose up -d --scale app=N`; app không có `container_name` hay `ports`.
2. [Cấu hình gateway](../../gateway/limits.conf) dùng `upstream` với `least_conn` và
   `server app:8080 resolve`: DNS của Docker trả IP mọi replica, Nginx phân giải lại mỗi 5 giây nên nhận
   replica mới hoặc đã thay mà không cần reload.
3. Replica lỗi: `proxy_connect_timeout 2s`, `max_fails=1 fail_timeout=5s`. Nginx mặc định chỉ thử lại
   trên replica khác với request idempotent (`error`, `timeout`), không gửi lại POST.
4. Gateway ghi đè toàn bộ `X-Forwarded-For/Proto/Host`, xóa `Forwarded`, `X-Forwarded-Port/Prefix`.
   Proxy tin cậy được bảo đảm bằng mạng: chỉ gateway gọi được app trong mạng Compose, CI kiểm app
   không publish cổng. Rate limit của app vì vậy thấy đúng IP client.
5. `limit_req` 30 request/phút theo IP, burst 20, cho `/api/v1/auth/`, chung cho mọi replica. Vượt ngưỡng
   trả `429` JSON cùng khung `ErrorResponse`, kèm `Retry-After: 2`. Bucket4j trong app giữ nguyên làm
   lớp thứ hai khi gọi thẳng app.
6. TLS chưa bật ở gateway: chấm dứt TLS ở load balancer/hạ tầng phía trước. Khi cần, thêm `listen 443 ssl`
   và mount chứng chỉ vào gateway.

## Phương án đã cân nhắc

| Phương án | Đánh đổi |
|---|---|
| `proxy_pass http://app:8080` không upstream | Chỉ phân giải DNS lúc khởi động, round-robin, không nhận replica mới |
| Round-robin mặc định | Request nặng (restore, JSON 2 MiB) dồn vào một replica; `least_conn` cân theo kết nối đang mở |
| Sticky session | Không cần vì app stateless |
| Rate limit chung bằng Redis cho Bucket4j | Đúng tuyệt đối nhưng thêm Redis; gateway đủ cho một Nginx |
| `forward-headers-strategy: native` với `internal-proxies` | Chặn giả mạo khi app lộ cổng, nhưng đổi cách ghép `X-Forwarded-Host` (shareUrl) và cần kiểm lại |
| Traefik / HAProxy | Không thêm gì Nginx thiếu ở quy mô này; Nginx đã dùng cho ADR-011 |

## Hệ quả

- Giới hạn `/auth/` theo IP chỉ đúng khi có một gateway. Nhiều gateway thì mỗi bản đếm riêng.
  Người dùng sau cùng NAT chia chung 30 request/phút.
- Nếu ai đó publish cổng app ra ngoài, client có thể giả `X-Forwarded-For` để né rate limit của app.
  CI chặn việc này với compose prod.
- Request đang chạy trên replica bị tắt đột ngột vẫn lỗi; tắt êm thuộc ADR-002.
- `docker-compose.a.yml` cố định cổng của một app; đo nhiều replica dùng file prod với
  `GATEWAY_PORT=127.0.0.1:18082` (xem README).

## Kiểm chứng

CI job `Deployment and security checks` chạy compose prod với `--scale app=2` và kiểm:

| Kiểm tra | Điều kiện đạt |
|---|---|
| 20 GET qua gateway | Metric `http_server_requests_seconds_count` của cả hai replica đều tăng |
| 40 POST `/api/v1/auth/login` liên tiếp | Có phản hồi `429` kèm `Retry-After: 2` từ gateway |
| Dừng một replica rồi gửi 20 GET `/api/v1/health` | Cả 20 trả 200 |

[CI sau PR #5](https://github.com/HmmOrange/DiagramIO/actions/runs/49135166379) đạt kiểm tra
triển khai. Ngày 14/12/2026, [notebook](../../notebooks/diagramio-deploy.ipynb) đo GET cùng
một sơ đồ public 32 node, 4 client, làm nóng 2 giây và đo 5 giây mỗi cấu hình.
JDK 21, PostgreSQL 15.15, Nginx 1.30.9 một worker trên Windows. Mỗi JVM dùng Xmx 256 MiB
và ActiveProcessorCount=2. Lab dùng địa chỉ loopback tĩnh thay cho DNS Docker và không dùng
shared zone của upstream. Tên vùng rate limit đổi sau reload trên Windows.

| Replica | RPS thành công | p95 (ms) | Số HTTP 200 theo upstream | 5xx |
|---|---:|---:|---|---:|
| 1 | 866,0 | 6,77 | 4332 | 0 |
| 2 | 828,2 | 7,20 | 2202 / 1944 | 0 |
| 3 | 781,4 | 7,89 | 1802 / 1086 / 1022 | 0 |

Tắt đột ngột một JVM ngẫu nhiên giữa lượt 8 giây với 3 replica, cả 7192 GET trả 200,
không lỗi mạng. Nginx đã chia tải và duy trì lượt đọc khi mất một app. Trong phép đo ngắn
trên cùng máy, thêm replica không tăng RPS. Không dùng số liệu này để dự báo năng lực production.
