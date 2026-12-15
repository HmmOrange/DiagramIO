# ADR-006: Cache sơ đồ (Caffeine, Redis)

- **Trạng thái:** Proposed
- **Người phụ trách:** C
- **Mục PLAN:** 6 (tầng 4, P2)
- **Phụ thuộc:** ADR-001, ADR-003, ADR-016
- **Cờ:** `app.features.cache.mode` = `off` (mặc định) | `caffeine`; chỉnh thêm `app.features.cache.maxsize`
  (mặc định `64MB`) và `app.features.cache.expireafteraccess` (mặc định `10m`)

## Bối cảnh

- `GET /diagrams/{id}` và `GET /shares/{token}` đọc cả cột `data` (JSONB, tới 2 MB) mỗi lần, qua
  `DiagramAccess.require` → `DiagramRepository.findById`. Đây là đường đọc nặng nhất còn lại sau ADR-025.
- Từ ADR-001, app chạy N replica sau Nginx (`least_conn`). Cache local thông thường (khóa theo `id`, xóa khi
  ghi, TTL) **sai** khi có nhiều replica: replica A ghi thì replica B không biết. Bản cũ trong B có thể là
  bản lúc sơ đồ còn công khai, mà quyền lại được kiểm trên chính object lấy từ cache, nên B sẽ trả dữ liệu
  đã chuyển sang riêng tư hoặc đã xóa. Muốn sửa theo cách đó thì phải có kênh báo xóa giữa các replica
  (Redis pub/sub).
- `Diagram` có setter và service sửa thẳng object nhận được (`updateDiagram`, `restore`).
- PostgreSQL `jsonb` chuẩn hóa JSON khi lưu (sắp lại khóa, bỏ khoảng trắng), nên JSON đọc lại khác chuỗi
  client gửi lên.

## Quyết định

1. **Tách "kiểm tra" khỏi "nội dung".** Mỗi lần đọc vẫn hỏi CSDL một truy vấn nhẹ `findAccessInfo`
   (`id, owner_id, is_public, version`, không đọc `data`). `DiagramAccessInfo` có thêm `version`; ADR-008
   (ETag) dùng lại đúng trường này.
2. **Cache khóa theo `(id, version)`**, giá trị là `Diagram` đầy đủ. Mỗi version chỉ ứng với một trạng thái đã
   commit, nên entry không bao giờ cũ: không cần xóa cache giữa các replica, không cần Redis để đúng.
   - Replica khác vừa sửa: version mới, cache miss, đọc lại.
   - Đổi công khai sang riêng tư: `@Version` cũng tăng, nên quyền được kiểm trên trạng thái mới.
   - Đã xóa: truy vấn nhẹ không thấy dòng, trả 404 dù cache còn entry.
3. **Decorator ở `infrastructure`:** `CachingDiagramRepository` cài đặt `DiagramRepository`, bọc
   `DiagramRepositoryAdapter`. `CacheConfig` dùng `@ConditionalOnProperty(name = "app.features.cache.mode", havingValue = "caffeine")`
   cho cả bean `@Primary` và `MeterBinder`; `DiagramCacheProperties` kiểm tra `maxsize > 0` và `expireafteraccess > 0`
   lúc khởi động. `DiagramRepository` thêm đường tra cứu theo version đã biết (`findById(id, version)`,
   `supportsVersionedLookup()`): ngoại lệ có chủ đích duy nhất trong `domain` nằm ở `DiagramAccess.require`
   (kiểm tra quyền trên `findAccessInfo` trước khi tải/cache `data` để chặn 401/403 làm bẩn cache và tái sử dụng
   `DiagramAccess.load` cho ADR-008, đồng thời giữ nguyên 1 truy vấn ở mốc `mode=off` để không làm lệch đo
   ablation). `DiagramService` giữ nguyên một luồng duy nhất.
4. **Caffeine trong từng instance:** `maximumWeight` theo byte sát với Compact Strings của JVM (1 byte/ký tự với
   chuỗi Latin-1/ASCII, 2 byte/ký tự khi có UTF-16 + 512 byte mỗi entry), `expireAfterAccess` để dọn entry cũ,
   `recordStats` để có hit ratio. Gom các lượt miss đồng thời trùng `(id, version)` bằng bảng `inFlight`
   (`ConcurrentHashMap<Key, CompletableFuture>`) **bên ngoài** Caffeine rồi mới `cache.put`, tránh giữ khóa
   hash-bin / chặn `evictionLock` của Caffeine trong lúc chờ DB I/O.
5. **Không ghi vào cache trong transaction.** Transaction có thể đã sửa dòng rồi rollback, khi đó
   `(id, version)` gắn với nội dung chưa từng commit. Vẫn đọc cache được trong transaction (restore, tạo phiên bản).
6. **Không write-through khi lưu.** Kết quả của `save` mang chuỗi JSON client gửi, chưa qua chuẩn hóa `jsonb`.
   Nếu đưa vào cache, cùng một version sẽ trả JSON khác nhau tùy instance có cache hay không. Khi lưu, instance
   chỉ bỏ entry của version cũ cho đỡ tốn bộ nhớ.
7. **Trả bản sao** mỗi lần đọc và lưu bản sao vào cache, để service sửa object không làm hỏng cache.
8. **Metric:** `cache_gets_total{cache="diagram",result="hit|miss"}`, `cache_evictions_total`, `cache_size` của
   Micrometer, cộng `diagramio_cache_weight_bytes{cache="diagram"}`.
9. **Chưa làm Redis.** Giá trị `redis` cho `mode` hiện làm app không khởi động, để không ai tưởng đã bật.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Caffeine khóa `(id, version)`, kiểm version bằng truy vấn nhẹ mỗi lần | Đúng với N replica mà không cần kênh báo xóa; chặn 401/403 làm bẩn cache mà vẫn giữ C0 = 1 truy vấn | Vẫn một truy vấn mỗi request; mỗi replica nạp cache riêng; `DiagramAccess` có thêm nhánh `supportsVersionedLookup()` | Chọn |
| Caffeine khóa `id`, xóa khi ghi, TTL ngắn | Không truy vấn khi trúng | Sai khi N replica: lộ dữ liệu đã chuyển riêng tư hoặc đã xóa trong cửa sổ TTL | Loại |
| Caffeine + Redis pub/sub báo xóa (như vietsosad) | Trúng cache không cần truy vấn | Thêm Redis và giao thức nhất quán; mất tin nhắn thì phục vụ bản cũ | Loại ở bước này |
| Redis làm cache dùng chung (như brownfox2k6) | Các replica dùng chung lần trúng, không tốn heap | Mỗi lần trúng vẫn qua mạng và deserialize tới 2 MB, gần bằng chi phí muốn bỏ; thêm một điểm lỗi | Chỉ xét khi số đo cho thấy hit ratio thấp vì N replica và DB vẫn là nút cổ chai |
| Spring `@Cacheable` | Ít code | Annotation Spring trong domain service, vi phạm AGENTS.md; khó khóa theo version | Loại |
| Cache danh sách, snapshot phiên bản, token chia sẻ | | Danh sách đã nhẹ (ADR-025) và khó xóa đúng; snapshot thuộc adapter của B; token thuộc ADR-007 | Không làm ở ADR này |

## Hệ quả

- **Tốt:**
  - Đọc lặp lại không còn đọc cột `data` từ CSDL; sơ đồ càng lớn càng lợi.
  - Đúng ngay khi chạy nhiều replica, kể cả khi đổi quyền hay xóa.
  - Đường đọc qua link chia sẻ (`getDiagramByShareToken`) được hưởng luôn.
- **Xấu:**
  - Trúng cache vẫn tốn một truy vấn theo khóa chính; miss tốn hai truy vấn thay vì một.
  - Mỗi replica giữ một bản cache, tối đa `maxsize` heap mỗi replica (mặc định 64 MB, heap ~537 MB với
    `mem_limit: 768m` và `MaxRAMPercentage=70`).
  - Nếu tắt `app.features.readmodel.access` (ADR-026) thì truy vấn nhẹ thành nạp cả sơ đồ, cache vô dụng.
  - Cache nhỏ hơn tập đang đọc làm chậm đi so với không có cache (xem Kiểm chứng), nên không bật mù quáng.
- **Ràng buộc cho người khác:**
  - Mọi câu SQL native ghi bảng `diagrams` phải tự `version = version + 1` (B, ADR-005). Nếu không, cache
    trả nội dung cũ cho version cũ.
  - Không được đổi `owner_id` hay bất cứ cột nào mà không qua `@Version`.

## Kiểm chứng

- **Giả thuyết:**
  1. Bật hay tắt cache, kết quả nghiệp vụ (status, body) như nhau, kể cả khi nhiều instance cùng ghi.
  2. Đọc lặp lại cùng version trúng cache; thay đổi ở instance khác thấy ngay ở lần đọc sau.
  3. Cache giảm độ trễ `GET /diagrams/{id}` rõ hơn khi sơ đồ lớn.
- **Kết quả (Windows 11, JDK 21.0.3, Docker Desktop):**

  | Kiểm tra | Kết quả |
  |---|---|
  | `CachingDiagramRepositoryTest` (16 test): trúng cache, thay đổi ở nơi khác, đổi riêng tư, đã xóa, service sửa object trả về, bỏ entry cũ khi lưu, không ghi cache trong transaction, giới hạn byte (Latin-1 vs UTF-16), tra cứu theo version đã biết, gom miss đồng thời (single-flight ngoài khóa Caffeine) và truyền lỗi khi DB hỏng, đổi version giữa 2 truy vấn không poison khóa cũ, 401/403 trên GET và PUT không đọc data / không bẩn cache | Đạt |
  | `CacheConfigTest`: `off` dùng thẳng adapter không trùng bean; `caffeine` bọc và xuất `MeterBinder`; `CAFFEINE` hợp lệ; `redis` và `maxsize`/`expireafteraccess <= 0` làm app không khởi động | 5/5 đạt |
  | `DiagramCacheIntegrationTest` (PostgreSQL thật, 2 instance có cache riêng): update, đổi riêng tư (401), xóa (404), PUT cũ (409 và cả hai cache vẫn đúng), restore ở instance này thấy ở instance kia, restore qua instance có cache | 8/8 đạt |
  | `DiagramCacheE2eTest` (HTTP, cache bật): đọc lặp trúng cache và body giống nhau; update, riêng tư (401/403), 409, restore, xóa; request 401/403 không đụng cache và metric tự gắn vào `MeterRegistry` | 7/7 đạt |
  | `./mvnw test` (cache tắt) | 596/596 đạt |
  | `APP_FEATURES_CACHE_MODE=caffeine ./mvnw test` (cả bộ test với cache bật) | 586/588; 2 test lỗi là test kiểm **giá trị mặc định** của cờ (`CacheConfigTest.offByDefault...`, `FeatureFlagsReporterTest.springBootApplication...`), lỗi vì chính biến môi trường đó |
  | Docker Compose (`-p c-cache`, 1 replica), script kiểm đúng/sai qua HTTP ở cả `off` và `caffeine`: GET lặp, PUT rồi GET, PUT cũ 409, riêng tư 401, xóa 404 | 5/5 đạt ở cả hai cấu hình |

  Đo sơ bộ cùng image, 300 GET tuần tự sau 20 GET khởi động, 1 client Python trên host, 2 lượt mỗi cấu hình:

  | Kích thước `data` | p50 `off` | p50 `caffeine` | p95 `off` | p95 `caffeine` | Hit / miss khi bật |
  |---|---|---|---|---|---|
  | ~200 KB | 11,1 / 10,7 ms | 9,3 / 9,2 ms | 36,3 / 34,3 ms | 35,5 / 33,0 ms | 300 / 0 |
  | ~1,8 MB | 33,9 / 34,6 ms | 24,0 / 25,1 ms | 55,3 / 56,8 ms | 47,6 / 53,2 ms | 300 / 0 |

  p50 giảm khoảng 15 % (200 KB) và 28 % (1,8 MB). p95 gần như không đổi: phần còn lại là ghi JSON ra response
  và mạng Docker Desktop. Đây chỉ là chạy thử, không phải số đo để chốt ADR.

- **Đo dưới tải đồng thời (13/12/2026, cùng máy):** client Python vòng kín, CPU container đọc từ cgroup.
  Mỗi cấu hình khởi động lại app, chạy hết 4 kịch bản để làm nóng (bỏ kết quả) rồi mới đo 20 s mỗi kịch bản.
  Kịch bản: A = 16 luồng đọc một sơ đồ 1,8 MB; B = 16 luồng đọc một sơ đồ 5 KB; C = 16 luồng đọc ngẫu nhiên
  300 sơ đồ 200 KB; D = 8 luồng trên một sơ đồ 200 KB, 1/3 request là PUT.

  Cấu hình 1: 1 replica (`cpus: 1.0`), PostgreSQL không giới hạn CPU, `maxsize` 64 MB, 2 vòng đảo thứ tự:

  | Kịch bản | rps `off` | rps `caffeine` | p95 `off` → `caffeine` | CPU PG ms/req `off` → `caffeine` | Hit |
  |---|---|---|---|---|---|
  | A hot 1,8 MB | 101 / 104 | 116 / 106 | 240 / 219 → 182 / 200 ms | 12,8 → 0,3 | 1,0 |
  | B hot 5 KB | 1465 / 1830 | 1727 / 1648 | ngang nhau (nhiễu) | 0,24 → 0,13 | 1,0 |
  | C 300 × 200 KB | 782 / 757 | **481 / 585** | **39 / 41 → 80 / 73 ms** | 1,7 → 1,0 | 0,56 |
  | D đang sửa | 374 / 323 | 328 / 382 | ngang nhau (nhiễu) | 2,9 → 1,3 | 0,87 |

  Riêng kịch bản C khi nới `maxsize` lên 160 MB: hit 1,0, rps 560 so với 543 của `off` cùng lượt, CPU PG
  1,85 → 0,19 ms/req. Thời gian dừng do GC không tăng ở cấu hình 64 MB (14 so với 18 ms/s khi `off`), nên
  GC không phải nguyên nhân gây chậm; nguyên nhân chính xác chưa xác định.

  Cấu hình 2: 3 replica sau gateway (ADR-001), PostgreSQL giới hạn `cpus: 1.0`, `maxsize` 160 MB, 1 lượt:

  | Kịch bản | rps `off` → `caffeine` | p95 `off` → `caffeine` | CPU PG ms/req |
  |---|---|---|---|
  | A hot 1,8 MB | 62,5 → 118,5 (+90 %) | 460 → 163 ms | 15,0 → 0,27 |
  | B hot 5 KB | 1555 → 2605 (+68 %) | 22,9 → 12,7 ms | 0,30 → 0,12 |
  | C 300 × 200 KB | 467 → 721 (+54 %) | 70 → 38 ms | 2,04 → 0,25 |

  Ở cấu hình 2 khi `off`, PostgreSQL dùng hết 1 CPU (62,5 rps × 15 ms ≈ 0,94 CPU), nên thêm replica app không
  tăng được throughput. Bật cache thì giới hạn chuyển sang các replica app, và thêm replica có tác dụng.

- **Kết luận tạm:**
  - Cache có lợi khi PostgreSQL là nút cổ chai (nhiều replica dùng chung một DB ít CPU), sơ đồ lớn, đọc lặp lại,
    và **tập sơ đồ hay đọc nằm vừa trong `maxsize`**.
  - Khi app là nút cổ chai (1 replica, DB thừa CPU) thì throughput gần như không đổi; chỉ CPU của DB giảm.
  - Khi cache chỉ chứa được khoảng một nửa tập đang đọc (hit ≈ 0,56), throughput **giảm** 25–40 %.
    `maxsize` phải được chọn theo tập dữ liệu đọc thật; hit ratio trên Prometheus là chỉ số phải theo dõi.
  - Hàm cân trước đây tính cứng 2 byte/ký tự (khiến `64 MB` chỉ chứa ~32 MB JSON ASCII và đẩy hit xuống 0,56 ở
    kịch bản C); đã đổi sang tính sát theo Compact Strings (1 byte Latin-1 / 2 byte UTF-16) và gom miss đồng thời
    ngoài khóa Caffeine (`inFlight` `CompletableFuture`). Cần đo lại kịch bản C (cả `64 MB` lẫn `32 MB`) ở lượt
    notebook chính thức.
- **Chưa kiểm (để chuyển `Accepted`):**
  - `notebooks/diagramio-read-cache.ipynb`: tải đọc/ghi 90/10 nhiều client, N replica, ≥ 3 lần mỗi cấu hình,
    p95, hit ratio từ Prometheus, số lần đọc khối và thời gian truy vấn từ `pg_stat_statements`.
  - So với ETag (ADR-008): nếu 304 đã gánh phần lớn lượt đọc lặp thì cache có còn đáng giữ không.
