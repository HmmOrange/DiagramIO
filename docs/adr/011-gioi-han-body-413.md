# ADR-011: Trả 413 trước khi parse body

- **Trạng thái:** Accepted
- **Người phụ trách:** A
- **Mục PLAN:** 11 (tầng 1, P0)
- **Phụ thuộc:** ADR-017
- **Cờ:** Không có. Giới hạn đầu vào luôn bật, kể cả khi gọi thẳng app.

## Bối cảnh

`DiagramData.of` kiểm tra kích thước trường `data` sau khi Jackson đã dựng cây JSON.
Các API đăng nhập và đăng ký cũng nhận body, dù không sử dụng `DiagramData`.
Cần từ chối sớm cả yêu cầu có `Content-Length` và yêu cầu gửi từng phần (chunked).

## Quyết định

1. Giữ mức 2 MiB cho `data`. Cộng 64 KiB cho tiêu đề, phiên bản, các trường còn lại và
   khoảng trắng. Giới hạn toàn bộ body là 2.162.688 byte, tính theo byte thực nhận.
2. [WebConfig](../../src/main/java/com/diagramio/config/WebConfig.java) đăng ký
   [RequestBodyLimitFilter](../../src/main/java/com/diagramio/infrastructure/security/RequestBodyLimitFilter.java)
   cho `/api/v1/*` trước Spring Security và MVC. Nếu độ dài đã biết vượt ngưỡng, trả
   `413` ngay mà không đọc body. Tomcat chỉ gửi `100 Continue` khi app bắt đầu đọc.
   Với client đã gửi dữ liệu, Tomcat có thể đọc bỏ tối đa 4 MiB sau khi từ chối để client
   nhận được phản hồi. Giới hạn đọc bỏ không làm tăng kích thước body được chấp nhận.
3. Nếu chưa biết độ dài, đọc tối đa giới hạn cộng một byte. Dùng chung bộ đệm
   `CachedPrefixRequest` với filter giới hạn đăng nhập. Chỉ phát lại cho bước tiếp theo
   khi đã đọc hết và không vượt ngưỡng. Việc này bao gồm cả byte nằm sau một JSON hoàn chỉnh.
4. Jackson giới hạn độ dài tài liệu theo cùng ngưỡng và độ sâu tối đa 128 cấp.
   JSON sai hoặc quá sâu trả `400`. Khi body nằm trong ngưỡng, quy tắc `400` nếu
   `data` quá 2 MiB vẫn áp dụng.
5. [Nginx](../../gateway/limits.conf) đặt `client_max_body_size 2112k`, đọc đủ body trước
   khi chuyển tiếp và dùng `error_page` trả `413` theo cùng cấu trúc `ErrorResponse`.
   Đường dẫn lỗi bỏ query. Môi trường A dùng một app để kiểm thử giới hạn, phần cân bằng
   tải thuộc ADR-001.

## Phương án đã cân nhắc

| Phương án | Đánh đổi |
|---|---|
| Chỉ kiểm tra ở Nginx | Bỏ sót client gọi thẳng app |
| Chỉ kiểm tra Content-Length | Không xử lý được body chưa biết độ dài |
| Đếm byte khi Jackson đọc | Có thể đã dựng một phần cây hoặc dừng ngay sau giá trị JSON đầu tiên |
| Đọc có giới hạn khi thiếu độ dài | Tốn bộ đệm tạm cho mỗi request chunked, kiểm tra được toàn bộ body trước khi parse |

## Hệ quả

- Cần đồng bộ ngưỡng ở app, Nginx, OpenAPI và notebook khi điều chỉnh giới hạn.
- Mỗi request chưa biết độ dài cần bộ đệm tạm. Tải đồng thời làm tăng nhu cầu heap.
  Nginx có thể ghi body xuống vùng tạm trước khi chuyển tiếp.
- Độ sâu áp dụng cả các trường lồng trong `data`. Client nên gửi JSON gọn vì khoảng trắng
  và chuỗi escape vẫn chiếm byte trong body.

## Kiểm chứng

Kiểm tra [bộ lọc](../../src/test/java/com/diagramio/infrastructure/security/RequestBodyLimitFilterTest.java)
và [HTTP](../../src/test/java/com/diagramio/e2e/RequestBodyLimitE2eTest.java) bằng `./mvnw verify`.
Chạy [notebook](../../notebooks/diagramio-deploy.ipynb) theo [README](../../README.md)
để đo heap trước và sau mỗi đợt 20 request. Sinh lại notebook bằng
`python notebooks/tools/build_deploy_notebook.py`. Sau khi lưu và đóng notebook, ghi metadata lần đo bằng
`python notebooks/tools/bench_meta.py stamp notebooks/diagramio-deploy.ipynb target/results/adr011/meta.json`.

Ngày 13/12/2026, chạy JAR với JDK 21, Spring Boot 3.4.5, PostgreSQL 15.20 và Nginx 1.30.9
trên Windows. Nginx dùng cấu hình trong repo với địa chỉ và cổng thay bằng loopback của lượt đo.

| Kiểm tra | Kết quả |
|---|---|
| Body đúng 2.162.688 byte với thông tin đăng nhập hợp lệ, gửi thường và chunked | Cả hai trả 200 |
| Thêm một byte sau JSON hoàn chỉnh, gửi thường và chunked | Cả hai trả 413, không đưa query vào trường `path` |
| Dữ liệu sơ đồ đúng 2 MiB kèm metadata | Lưu thành công, HTTP 200 |
| JSON lồng quá 128 cấp | HTTP 400, phiên bản sơ đồ không đổi |
| 3 MiB, gọi thẳng app hoặc qua Nginx, mỗi đường 15 lần với Content-Length và 15 lần chunked | 60/60 trả 413 với JSON đúng cấu trúc |
| Heap JVM sau GC, trước và sau mỗi 20 request | 40,684 → 40,822 → 40,816 → 40,818 MiB |

Sau đợt đầu, ba mẫu chênh nhau tối đa 0,006 MiB. Đây là phép đo tuần tự với `-Xmx384m`
và `jcmd GC.run` trước mỗi mẫu, không phản ánh đỉnh bộ nhớ khi nhiều client gửi cùng lúc.
Compose đã qua `config`. Máy đo không có Docker Engine để chạy toàn bộ stack bằng container.
Trong bản sao kiểm thử dùng PostgreSQL tạm thay cho Testcontainers, Maven `verify` đạt
546/546 test. OpenAPI xuất từ JAR khớp file trong repo, cả 10 thao tác nhận body có mô tả lỗi 413.

Đo lại ngày 14/12/2026 với `data.snapshot-db-copy=true`, JAR `-Xmx256m` và Nginx loopback.
Notebook gửi tới `/api/v1/diagrams` để giới hạn tần suất đăng nhập không chen vào phép đo.
Cả 60/60 request trả 413. Heap sau GC lần lượt là 39,201 → 39,269 → 39,273 → 39,275 MiB.
