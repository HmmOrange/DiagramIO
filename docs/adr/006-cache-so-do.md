# ADR-006: Cache sơ đồ (Caffeine, Redis)

- **Trạng thái:** Proposed
- **Người phụ trách:** C
- **Mục PLAN:** 6 (tầng 4, P2)
- **Phụ thuộc:** ADR-001, ADR-003, ADR-016, ADR-026
- **Cờ:** `app.features.cache.mode=off|caffeine|redis|tiered` (mặc định `off`); Redis:
  `app.features.cache.ttl` (mặc định `1h`), kết nối ở `app.cache.redis.url`, `app.cache.redis.timeout`; bộ nhớ:
  `app.features.cache.maxsize` (mặc định `64MB`), `app.features.cache.expireafteraccess` (mặc định `10m`)

## Bối cảnh

`GET /api/v1/diagrams/{id}` đọc cả cột `data` (JSON tới 2 MB) từ PostgreSQL mỗi lần. Khi nhiều instance app
(ADR-001) dùng chung một PostgreSQL, việc đọc và giải nén cột này là phần nặng nhất ở CSDL. PLAN mục 6 cho phép
thêm cache, với điều kiện chạy nhiều instance thì cache phải đúng trên mọi instance, và chỉ giữ lại khi số đo
chứng minh có lợi.

Có ba cách giữ cache, chọn bằng cờ để đo cạnh nhau trên cùng một bản code: trong bộ nhớ từng instance
(Caffeine), dùng chung mọi instance (Redis), hoặc hai tầng (Caffeine trước, Redis sau). Hai cách đầu đã được đo
riêng ở nhánh `perf/caffeine-diagram-cache` và `perf/redis-diagram-cache`.

## Quyết định

1. **Khóa theo `(id, version)`, kiểm version bằng truy vấn nhẹ mỗi lần.** Mỗi lần đọc vẫn gọi
   `findAccessInfo` (id, owner, công khai, version; không đọc `data`, ADR-026), rồi mới lấy nội dung ở khóa
   `diagram:{id}:v{version}`. Một version chỉ ứng với một trạng thái đã commit, nên entry không bao giờ cũ:
   - Instance khác vừa sửa: version mới, khóa mới, cache miss, đọc lại.
   - Đổi công khai sang riêng tư: `@Version` cũng tăng, nên quyền được kiểm trên trạng thái mới.
   - Đã xóa: truy vấn nhẹ không thấy dòng, trả 404 dù Redis còn entry.

   Không cần xóa cache sau commit hay pub/sub giữa các instance. Điều kiện: mọi thay đổi dòng `diagrams` phải
   tăng `version` (JPA `@Version` làm việc này; SQL native ghi bảng này cũng phải tự tăng).
2. **Kiểm quyền trước khi tải `data`.** `DiagramRepository` có thêm `findById(id, version)` và
   `supportsVersionedLookup()`. Khi repository có đường tra theo version (tức là có cache),
   `DiagramAccess.require` kiểm quyền trên `findAccessInfo` trước, rồi `DiagramAccess.load` lấy nội dung theo
   version đã biết (kiểm lại quyền nếu version đổi giữa hai bước). Request 401/403 vì thế không đọc `data` và
   không ghi gì vào cache. Đây là nhánh duy nhất trong `domain` phụ thuộc vào việc có cache; khi `mode=off`,
   `require` vẫn là một truy vấn như trước để không làm lệch số đo ablation (ADR-016).
3. **Decorator ở `infrastructure`.** `CachingDiagramRepository` bọc `DiagramRepositoryAdapter` và dùng một
   `DiagramCacheStore`. `RedisDiagramCacheStore` là bản cài đặt bằng Lettuce, dùng thẳng `lettuce-core` (không
   dùng `spring-boot-starter-data-redis`, để khi cache tắt không có auto-config hay health indicator Redis).
   `CaffeineDiagramCacheStore` giữ sơ đồ trong bộ nhớ instance, giới hạn theo byte ước lượng của JSON
   (`maxsize`) và bỏ entry lâu không đọc (`expireafteraccess`); mỗi lần đọc trả bản sao.
   `TieredDiagramCacheStore` ghép hai cái trên (quyết định 12). `CacheConfig` chỉ tạo nơi lưu mà `mode` cần; khi
   `mode=off` không tạo bean cache nào.
4. **Giá trị nhị phân gọn** (`DiagramBinaryCodec`): JSON ghi nguyên UTF-8, các trường khác độ dài cố định, byte
   đầu là phiên bản định dạng. Đổi định dạng thì tăng phiên bản: entry cũ bị coi là miss, không cần xóa Redis.
5. **Redis chỉ là cache:** không lưu xuống đĩa (`--save ""`, `--appendonly no`), giới hạn bằng `maxmemory`, đầy
   thì bỏ entry ít dùng (`allkeys-lfu`). Mỗi entry còn có TTL (`app.features.cache.ttl`) để dọn version cũ. Khi
   chính instance lưu sơ đồ thì xóa khóa của version trước cho đỡ tốn bộ nhớ.
6. **Redis lỗi thì đọc CSDL (fail-open).** Lệnh có timeout (`app.cache.redis.timeout`, mặc định 500 ms); mất kết
   nối thì Lettuce từ chối lệnh ngay. Sau một lỗi, bỏ qua Redis 5 giây rồi thử lại, để request không phải chờ
   timeout liên tục. Kết nối mở lần đầu khi cần, nên app vẫn khởi động khi Redis chưa sẵn sàng. Một entry hỏng
   chỉ là miss của riêng khóa đó.
7. **Không đọc hay ghi cache trong transaction.** Transaction có thể đã sửa dòng rồi rollback, khi đó
   `(id, version)` gắn với nội dung chưa từng commit. Đọc trong transaction (khôi phục, tạo phiên bản) đi thẳng
   CSDL.
8. **Không write-through khi lưu.** Kết quả của `save` mang chuỗi JSON client gửi, chưa qua chuẩn hóa `jsonb`
   (PostgreSQL sắp lại khóa). Nếu đưa vào cache, cùng một version sẽ trả JSON khác nhau tùy có trúng cache không.
9. **Single-flight trong từng instance:** nhiều request cùng miss một khóa thì chỉ một request đọc CSDL, các
   request kia chờ kết quả đó và nhận bản sao riêng (service sửa thẳng object nhận được).
10. **Metric theo tầng**, nhãn `layer="local|redis"`: `cache_gets_total{cache="diagram",layer,result="hit|miss"}`
    (cùng tên metric cache chuẩn của Micrometer); tầng `local` thêm `cache_evictions_total`, `cache_size`,
    `diagramio_cache_weight_bytes`; tầng `redis` thêm `diagramio_cache_failures_total{kind="error|bypass"}`. Ở
    `tiered`, lượt phải đọc CSDL là `miss` của tầng `redis`; tỉ lệ trúng chung là tổng `hit` hai tầng chia cho
    số lượt hỏi tầng `local`.
11. **Compose của C:** service `redis` (`redis:7.4-alpine`, non-root, read-only, không mở cổng) trong
    [docker-compose.c.yml](../../docker-compose.c.yml) dưới profile `redis`; `REDIS_MAXMEMORY` mặc định `256mb`.
    `mode=caffeine` không cần profile này.
12. **Hai tầng (`tiered`):** đọc bộ nhớ instance trước; trượt thì hỏi Redis, thấy thì chép về bộ nhớ để lần sau
    khỏi qua mạng; trượt cả hai mới đọc CSDL rồi ghi vào cả hai tầng. Xóa version cũ khi lưu cũng làm ở cả hai
    tầng. Khóa `(id, version)` nên tầng bộ nhớ không bao giờ giữ bản cũ, không cần báo xóa giữa các instance.
    Redis lỗi thì tầng bộ nhớ vẫn phục vụ.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Redis, khóa `(id, version)`, kiểm version bằng truy vấn nhẹ | Đúng với N instance mà không cần báo xóa; một bản dữ liệu cho mọi instance | Vẫn một truy vấn mỗi request; mỗi lần trúng vẫn kéo cả JSON qua mạng; thêm một dịch vụ phải vận hành | Chọn |
| Redis, khóa theo `id`, xóa sau commit | Bỏ được truy vấn nhẹ | Phải xóa đúng lúc ở mọi đường ghi; có khoảng đọc được dữ liệu cũ hoặc quyền cũ | Loại |
| Caffeine trong từng instance | Trúng cache không qua mạng | Mỗi instance tự làm đầy cache riêng; RAM nhân theo số instance | Có, `mode=caffeine` |
| Caffeine trước, Redis sau (hai tầng) | Sơ đồ hot trúng bộ nhớ không qua mạng; instance mới chép từ Redis thay vì đọc CSDL; Redis lỗi vẫn còn tầng bộ nhớ | RAM cả hai nơi; thêm một tầng để theo dõi | Có, `mode=tiered` |
| Spring `@Cacheable` | Ít code | Annotation Spring trong domain service, vi phạm AGENTS.md; khó khóa theo version | Loại |
| ETag/304 (ADR-008) | Không gửi lại sơ đồ chưa đổi | Chỉ giúp client có bản cũ | Bổ sung, không thay thế |

## Hệ quả

- Cache tắt mặc định; bật bằng `APP_FEATURES_CACHE_MODE=caffeine|redis|tiered`, hai chế độ sau cần thêm
  `--profile redis` trong compose của C.
- `caffeine` và `tiered` tốn RAM mỗi instance khoảng 2 lần `maxsize` (bản giữ trong cache cộng rác chờ GC), cần
  tăng `mem_limit` của app tương ứng.
- Mỗi lượt trúng cache vẫn gửi cả JSON từ Redis qua mạng tới app rồi tới client. Cache giảm việc của PostgreSQL,
  không giảm việc app phải gửi sơ đồ đi (xem Kiểm chứng).
- Redis là thêm một dịch vụ: phải theo dõi bộ nhớ, hit ratio, lỗi. Redis chết không làm lỗi request nhưng toàn bộ
  tải đọc quay về PostgreSQL.
- Nếu tắt `app.features.readmodel.access` (ADR-026), `findAccessInfo` nạp cả `data`, cache mất tác dụng;
  `CacheConfig` ghi cảnh báo khi gặp cấu hình này.
- Redis của ADR-007 (thu hồi link chia sẻ) có thể dùng chung dịch vụ này nếu sau này làm.

## Kiểm chứng

- **Test tự động:**

  | Test | Nội dung | Kết quả |
  |---|---|---|
  | `CaffeineDiagramCacheStoreTest` (4) | Trả bản sao đúng version, xóa đúng version, không lưu khi thiếu id/version, giới hạn theo byte | Đạt |
  | `TieredDiagramCacheStoreTest` (5) | Trúng bộ nhớ không hỏi Redis; instance khác lấy từ Redis một lần rồi từ bộ nhớ; trượt cả hai; xóa ở cả hai tầng; Redis lỗi thì bộ nhớ vẫn phục vụ | Đạt |
  | `CachingDiagramRepositoryTest` (17) | Trúng cache, instance thứ hai đọc được thứ instance đầu đã lưu, thay đổi ở nơi khác, đổi riêng tư, đã xóa, service sửa object trả về, xóa khóa version cũ khi lưu, không dùng cache trong transaction, nơi lưu chết thì đọc CSDL, single-flight và truyền lỗi, đổi version giữa hai truy vấn, 401/403 không đọc `data` | Đạt |
  | `RedisDiagramCacheStoreTest` (4, Redis thật) | Lưu và đọc lại kèm TTL, xóa đúng version, entry hỏng là miss mà không bỏ qua Redis, Redis không kết nối được thì miss và bỏ qua một lúc | Đạt |
  | `DiagramBinaryCodecTest` (3) | Giữ đủ trường, Unicode, nano giây, null; sai định dạng | Đạt |
  | `DiagramCacheIntegrationTest` (9, PostgreSQL và Redis thật) | Hai instance dùng chung Redis: instance 2 trúng thứ instance 1 lưu; sửa, đổi riêng tư, xóa, PUT cũ (409), khôi phục ở instance này thấy ngay ở instance kia; Redis chết vẫn đọc được | Đạt |
  | `DiagramCacheE2eTest`, `CaffeineDiagramCacheE2eTest`, `TieredDiagramCacheE2eTest` (7 mỗi chế độ, HTTP) | Như trên qua HTTP với đúng mã trạng thái, ở cả `redis`, `caffeine`, `tiered`; 401/403 không chạm cache; metric có mặt | Đạt |
  | `CacheConfigTest` (8) | Tắt thì không có bean cache; mỗi chế độ chỉ tạo nơi lưu nó cần và metric đúng tầng; bật Redis thì khởi động được khi Redis chưa chạy; giá trị sai (kể cả của tầng đang dùng) làm app không khởi động | Đạt |

- **Đo hiệu năng của `redis`** (2026-12-16, Docker Desktop 4 CPU / 9,7 GB, một máy):
  - Dữ liệu: 2500 sơ đồ, khoảng 345 MB JSON (60 % 20 KB, 30 % 150 KB, 10 % 800 KB). Mỗi kịch bản 16 luồng,
    20 giây, sau 10 giây làm nóng; mỗi cấu hình 2 lượt xếp ABBA, Redis tạo mới (rỗng) ở mỗi cấu hình.
  - Kịch bản: **Z** đọc theo Zipf (s = 1, vài sơ đồ rất hay được xem); **U** đọc ngẫu nhiên đều (xấu nhất cho
    cache); **W** như Z nhưng 10 % là PUT.
  - App: `mem_limit` 1280m, `cpus: 1.0` mỗi instance; Redis `cpus: 1.0`.

  **3 instance sau gateway, PostgreSQL 1 CPU** (rps trung bình 2 lượt, p95 của GET):

  | Kịch bản | Tắt | Redis 64 MB | Redis 256 MB |
  |---|---|---|---|
  | Z | 514 rps, p95 69 ms | 438 (−15 %), hit 0,70 | **602 (+17 %)**, p95 54 ms, hit 0,93 |
  | U | 584, p95 66 | 416 (−29 %), hit 0,16 | 604 (+3 %), p95 56, hit 0,66 |
  | W | 599, p95 54 | 551 (−8 %), hit 0,64 | **653 (+9 %)**, p95 44, hit 0,84 |
  | CPU PostgreSQL / request (Z) | 1,2 ms | 0,65 ms | 0,28 ms (−77 %) |

  **1 instance, PostgreSQL không giới hạn CPU** (app là nút cổ chai):

  | Kịch bản | Tắt | Redis 256 MB |
  |---|---|---|
  | Z | 357 rps | 313 (−12 %), hit 0,93 |
  | U | 407 | 291 (−29 %), hit 0,68 |
  | W | 550 | 329 (−40 %), hit 0,84 |
  | CPU app / request (Z) | 2,8 ms | 3,2 ms |

  - Redis tốn ít: 0,11–0,18 ms CPU mỗi request, bộ nhớ đúng bằng `maxmemory` (một bản cho mọi instance); mỗi
    app tăng khoảng 40 MB so với khi tắt.
  - Nhiễu giữa các lượt khoảng ±10–15 %, nên chỉ các chênh lệch lớn hơn mới có ý nghĩa.

- **Kết luận tạm:**
  - Redis chỉ có lợi khi PostgreSQL là nút cổ chai (nhiều instance dùng chung DB) **và** Redis chứa được phần
    lớn các sơ đồ hay đọc (hit ≥ khoảng 0,8): khi đó +9–17 % rps, p95 giảm 15–22 %, CPU PostgreSQL giảm tới 77 %.
  - Redis quá nhỏ (hit ≤ 0,7) thì **chậm hơn tắt cache** 8–29 %: mỗi lượt miss tốn thêm một lượt hỏi Redis, mã hóa
    và gửi cả sơ đồ lên Redis.
  - Khi app là nút cổ chai (1 instance), Redis luôn chậm hơn 12–40 %: lượt trúng vẫn phải kéo cả JSON qua mạng
    và giải mã ở app, tốn CPU app hơn đọc thẳng PostgreSQL.
  - Vì vậy giữ `mode=off` mặc định. Chỉ bật khi CPU PostgreSQL là giới hạn, đặt `maxmemory` đủ chứa tập sơ đồ
    hay đọc, và theo dõi hit ratio trên Prometheus.
- **Chưa kiểm (để chuyển `Accepted`):** đo trên nhiều máy thật (Redis và PostgreSQL ở máy riêng), dữ liệu thật
  ít lặp lại hơn (dữ liệu đo nén rất mạnh trong PostgreSQL), so với ETag (ADR-008) và với Caffeine trên cùng một
  lượt đo; đo `tiered`.
