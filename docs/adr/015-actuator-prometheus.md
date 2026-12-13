# ADR-015: Actuator và Prometheus

- **Trạng thái:** Proposed
- **Người phụ trách:** C
- **Mục PLAN:** 15 (tầng 1, P0)
- **Phụ thuộc:** ADR-017
- **Cờ:** không có (công cụ đo, không phải tối ưu; `MANAGEMENT_SERVER_PORT=-1` tắt các endpoint HTTP của actuator)

## Bối cảnh

Các tối ưu của C (ETag ADR-008, cache ADR-006) chỉ được giữ khi số đo chứng minh có lợi. Notebook đo từ
phía client cho biết RPS và độ trễ, nhưng không thấy được bên trong app: tải DB (pool kết nối), heap,
GC, tỉ lệ 304 hay hit ratio theo từng endpoint. Trước ADR này app không có Actuator hay Micrometer.

Ràng buộc:

- `SecurityConfig` thuộc A. Chuỗi chính bắt mọi request ngoài danh sách công khai phải xác thực
  (`anyRequest().authenticated()`).
- Khi management chạy ở port riêng, Spring Boot vẫn áp `springSecurityFilterChain` của app lên port đó
  (`ServletManagementChildContextConfiguration` lấy bean từ context cha). Nếu không làm gì,
  `/actuator/prometheus` trả 401.
- Link chia sẻ có token ngay trong path (`GET /api/v1/shares/{token}`). Token không được lọt vào nhãn metric.
- `docker-compose.yml` và `Dockerfile` thuộc A; C chỉ có file compose riêng.
- Khi chạy nhiều replica (ADR-001), số đo phải cộng được giữa các instance.

## Quyết định

1. **Thư viện:** `spring-boot-starter-actuator` và `micrometer-registry-prometheus` (version theo Spring Boot parent).
2. **Management port riêng 8081** (`management.server.port`, đổi bằng `MANAGEMENT_SERVER_PORT`). Port này
   không publish ra ngoài trong deploy; Prometheus gọi trong mạng Docker.
3. **Chỉ mở `health` và `prometheus`.** Không mở `metrics`, `env`, `configprops`, `beans`, `heapdump`,
   `threaddump`, `loggers`, `mappings`. `health` không hiện chi tiết (`show-details: never`); bật sẵn
   `health/liveness` và `health/readiness` để A dùng cho ADR-001/002 nếu muốn (lưu ý: `readiness` mặc định
   chỉ kiểm `readinessState` của app, không kiểm PostgreSQL).
4. **Chuỗi security riêng cho actuator, không sửa `SecurityConfig`, từ chối mặc định.** `ObservabilityConfig`
   khai báo một `SecurityFilterChain` `@Order(1)` bắt mọi endpoint actuator đang mở
   (`EndpointRequest.toAnyEndpoint()`), không gắn filter JWT/X-Share-Token/rate limit:
   - management port tách riêng (`ManagementPortType.DIFFERENT`): chỉ `health` và `prometheus` được mở
     (`permitAll`); mọi endpoint actuator khác trả 403, kể cả với user đã đăng nhập.
   - management port trùng port chính: mọi endpoint actuator trả 403, vì khi đó chúng nằm trên port công khai.
   - Từ chối bằng `setStatus(403)`, không dùng `sendError`, để request không đi tiếp sang `/error` và qua chuỗi chính.

   Không để endpoint actuator rơi xuống chuỗi chính, vì chuỗi chính chỉ đòi đăng nhập mà ai cũng tự đăng ký được:
   khi thử `include=*` với phương án "chỉ whitelist, còn lại để chuỗi chính lo", user tự đăng ký đọc được
   `/actuator/env` và `/actuator/heapdump` (heap chứa `JWT_SECRET`, mật khẩu DB).
   Khi port tách riêng, `/actuator/**` ở port chính không có endpoint nào và đi qua chuỗi chính (401/404).
5. **Metric có sẵn đủ dùng cho pha này:** `http_server_requests_seconds` (nhãn `uri` là template, không phải
   path thật), `hikaricp_connections_*`, `jvm_*`, `process_*`. Thêm nhãn chung `application="diagramio"`.
6. **Histogram cho độ trễ HTTP:** `percentiles-histogram` cho `http.server.requests`, giới hạn 1 ms – 10 s
   (61 bucket mỗi series, mỗi bước ~20 %). p95/p99 tính bằng `histogram_quantile` trên Prometheus, cộng được
   giữa nhiều instance. Không dùng vài mốc SLO thưa: p95 của API đọc chỉ 3–8 ms, ETag/cache (ADR-008/006) cần
   thấy chênh lệch cỡ 1 ms đúng trong khoảng này. Số chuỗi thời gian vẫn nhỏ (~790 mẫu mỗi lần scrape cho cả app).
7. **Metric riêng duy nhất ở bước này: cờ ablation.** `diagramio_feature_flag{name,value} 1`, mỗi cờ
   `app.features.*` đang có hiệu lực là một chuỗi thời gian (cùng nguồn với dòng log của ADR-016). Đồ thị
   Prometheus tự cho biết lúc đo đang bật cờ nào. Chọn gauge thay vì `/actuator/info` như ADR-016 gợi ý,
   vì gauge nằm cùng chỗ với số đo và ghép được bằng PromQL. Metric cho phát hiện dùng lại refresh token
   (ADR-010) và hit ratio cache (ADR-006) thêm ở ADR tương ứng, trong `infrastructure`/`config`;
   `domain` không dùng Micrometer (được khóa cứng trong `ArchitectureTest`).
8. **Môi trường của C:** `docker-compose.c.yml` bổ sung cho file gốc: bind `127.0.0.1:8081` của app để xem
   metric thô khi phát triển (bỏ khi chạy nhiều replica), thêm service `prometheus` (`prom/prometheus:v3.17.0`,
   profile `observability`, chỉ bind `127.0.0.1:9090`, có `healthcheck`, volume `prometheus_data` giữ dữ liệu
   2 ngày, chờ `app` healthy). Cấu hình ở `observability/prometheus.yml`, scrape mỗi 5 s, tìm target bằng DNS
   của service `app` nên tự thấy mọi replica khi `--scale app=N`.
9. **Không đưa actuator vào OpenAPI** (`springdoc.show-actuator` giữ mặc định tắt); `docs/openapi.yaml` không đổi.
   Bước kiểm tra OpenAPI trong CI chạy jar với `--management.server.port=-1` để không mở thừa port 8081.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Management port riêng + chuỗi security riêng cho actuator | Không sửa `SecurityConfig` của A; không lộ ra port công khai; không cần token để scrape | Phải nhớ không publish 8081 khi deploy | Chọn |
| Actuator chung port 8080, thêm `/actuator/**` vào danh sách công khai | Đơn giản | Sửa file của A; metric lộ ra Internet cùng API | Loại |
| Chung port, bảo vệ bằng Basic auth / token cho Prometheus | Không cần port riêng | Thêm một secret phải quản lý; vẫn sửa `SecurityConfig` | Loại |
| Chỉ đo từ client (Locust), không có Actuator | Không thêm phụ thuộc | Không thấy pool DB, GC, phân rã theo endpoint | Loại; client vẫn là nguồn số chính, Prometheus bổ sung |
| Thêm Grafana ngay | Dashboard đẹp để demo | Thêm một service; notebook gọi thẳng API Prometheus là đủ để đo | Hoãn, thêm khi cần demo |
| Percentile tính ở client (`percentiles: 0.95`) thay vì histogram | Ít chuỗi thời gian hơn | Không cộng được giữa nhiều instance | Loại |
| 12 mốc SLO (`2ms, 5ms, 10ms, 25ms, …, 10s`) thay cho `percentiles-histogram` | Ít bucket hơn 4,7 lần (13 so với 61 mỗi series) | Chỉ có mốc 5 ms và 10 ms quanh p95 thật (3–8 ms): cùng mẫu đo, p95 nội suy lệch +20–23 % | Loại |
| Whitelist `health`/`prometheus`, endpoint khác để chuỗi chính lo | Ít code | Chuỗi chính chỉ đòi đăng nhập: khi lỡ `include=*`, user tự đăng ký đọc được `env`, `heapdump` | Loại, thay bằng từ chối mặc định |

## Hệ quả

- **Tốt:**
  - Mỗi lượt đo có thêm số liệu từ bên trong app: p95 theo endpoint, pool kết nối, heap, GC, trạng thái cờ.
  - Không sửa `SecurityConfig`, `docker-compose.yml`, `Dockerfile`; không đổi API.
  - Sẵn liveness/readiness cho A (ADR-001/002) mà không bắt A phụ thuộc vào C.
- **Xấu / đánh đổi:**
  - Thêm Micrometer vào đường đi của mọi request; histogram tăng số chuỗi thời gian theo
    (uri × method × status × bucket). Chi phí phải đo (xem Kiểm chứng).
  - Ai deploy mà publish port 8081 ra ngoài thì lộ metric; port này phải giữ nội bộ (A ghi vào ADR-012).
  - `docker-compose.yml` bind `container_name` cố định, nên stack của C chưa chạy song song được với
    stack của người khác cho tới khi A gỡ (ADR-012).
- **Việc kéo theo:**
  - A: không publish 8081 trong compose deploy; có thể dùng `/actuator/health/readiness` cho ADR-002.
  - C: dùng Prometheus API trong `notebooks/diagramio-read-cache.ipynb`; thêm metric riêng khi làm ADR-010, 006.

## Kiểm chứng

- **Giả thuyết:**
  1. Metric chỉ đọc được ở management port, không cần đăng nhập ở đó, không đọc được ở port chính kể cả
     khi đã đăng nhập; endpoint nhạy cảm không mở.
  2. Không token nào (share token, access token, refresh token) xuất hiện trong output `/actuator/prometheus`.
  3. Chi phí của Micrometer + histogram nhỏ: cùng tải, p95 của `GET /api/v1/diagrams/{id}` tăng không quá 5 %
     so với image dựng từ commit ngay trước ADR này (không có Micrometer), và so với khi tắt histogram
     (`MANAGEMENT_METRICS_DISTRIBUTION_PERCENTILESHISTOGRAM_HTTP_SERVER_REQUESTS=false`). Đây là công cụ chứ
     không phải tối ưu, nên so hai commit được chấp nhận ở đây (khác quy tắc của ADR-016).
- **Kết quả (Windows 11, JDK 21.0.3, Docker Desktop 29.1.3):**

  | Kiểm tra | Kết quả |
  |---|---|
  | `FeatureFlagsMetricsTest`: mỗi cờ có hiệu lực thành một gauge giá trị 1, giá trị cờ ở nhãn `value`, biến môi trường thắng yml; không cờ thì không có gauge | 2/2 đạt |
  | `ArchitectureTest` (thêm luật `domain` không dùng `io.micrometer`), các `*ControllerTest` | Đạt |
  | `ObservabilityE2eTest` (Testcontainers): management port khác port chính; `/actuator/prometheus` 200 không cần đăng nhập, có `hikaricp_*`, `jvm_*`, `diagramio_feature_flag`, ≥ 40 bucket mỗi series; port chính trả 401 (ẩn danh) / 404 (đã đăng nhập); endpoint không mở không đọc được, kể cả khi đã đăng nhập; share/access/refresh token và id sơ đồ không có trong output | 6/6 đạt (giả thuyết 1, 2) |
  | `ObservabilityMisconfigE2eTest`: lỡ cấu hình `include=*` thì chỉ `health`, `prometheus` trả 200; `/actuator`, `env`, `heapdump`, `threaddump`, `configprops`, `beans`, `loggers`, `mappings`, `metrics`, `info` trả 403 cả khi ẩn danh lẫn khi đã đăng nhập | 1/1 đạt |
  | Chạy jar với management trùng port chính và `include=*`: `prometheus`, `health`, `env`, `heapdump` đều 403 (ẩn danh và đã đăng nhập); API vẫn 200 | Đạt |
  | Tắt histogram bằng `MANAGEMENT_METRICS_DISTRIBUTION_PERCENTILESHISTOGRAM_HTTP_SERVER_REQUESTS=false` | Không còn bucket, đúng |
  | `./mvnw verify` | Toàn bộ đạt |
  | `docker compose -p c -f docker-compose.yml -f docker-compose.c.yml --profile observability up --build --wait`: cả 3 container healthy; target `app:8081` `up`, scrape 8,8 ms, 786 mẫu mỗi lần | Đạt |
  | Tải thử 40 s, 1 client tuần tự (3 GET luân phiên, tổng ~189 RPS), so p95 phía client với p95 từ Prometheus | Bảng dưới; 0 lỗi 5xx |
  | Đo chi phí (giả thuyết 3) trong `notebooks/diagramio-read-cache.ipynb` | Chưa đo |

  | Endpoint | Số request | p95 client | p95 Prometheus (server) | p95 nếu chỉ có 12 mốc SLO* |
  |---|---|---|---|---|
  | `GET /api/v1/diagrams/{id}` | 3 422 | 6,05 ms | 3,16 ms | 7,47 ms (+23 %) |
  | `GET /api/v1/shares/{token}` | 3 422 | 7,28 ms | 4,29 ms | 8,76 ms (+20 %) |
  | `GET /api/v1/diagrams` | 3 422 | 6,97 ms | 3,93 ms | 8,46 ms (+21 %) |

  \* Áp cách nội suy của `histogram_quantile` lên chính mẫu đo phía client, với các mốc `2, 5, 10, 25, 50, 100` ms.
  Chênh lệch client – server (~3 ms) là chi phí mạng Docker Desktop và client Python; chỉ để kiểm đường ống,
  không phải số đo hiệu năng.

- **Ghi nhận khi chạy:**
  - `@SpringBootTest` mặc định không tạo registry Prometheus; test E2E cần `@AutoConfigureObservability`.
  - Endpoint actuator không mở (ngoài `include`) không có trong `EndpointRequest.toAnyEndpoint()`, nên ở management
    port nó đi qua chuỗi chính: 401 khi ẩn danh, 404 khi đã đăng nhập. Không lộ gì.
  - `hikaricp_connections_active` lấy mẫu mỗi 5 s nên hầu như luôn 0 khi request chỉ vài ms. Để đo tải DB
    nên dùng `rate(hikaricp_connections_usage_seconds_sum[1m])` (tổng thời gian giữ kết nối mỗi giây; lượt
    tải thử trên: 0,016) và `hikaricp_connections_pending`.
