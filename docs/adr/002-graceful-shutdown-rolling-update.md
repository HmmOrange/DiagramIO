# ADR-002: Graceful shutdown và rolling update

- **Trạng thái:** Accepted
- **Người phụ trách:** A
- **Mục PLAN:** 2 (tầng 4, P1)
- **Phụ thuộc:** ADR-001, ADR-015
- **Cờ:** `server.shutdown=graceful` mặc định. Người vận hành chủ động chạy script cập nhật.

## Bối cảnh

Khi app khởi động, Docker DNS có thể trả IP trước lúc app truy vấn được DB.
Khi app dừng, các worker Nginx cũ vẫn có thể đang gửi request tới nó.
Hai khoảng thời gian này đều có thể làm gián đoạn lượt đọc.

## Quyết định

1. Spring Boot [dừng mềm](https://docs.spring.io/spring-boot/3.4/reference/web/graceful-shutdown.html),
   giới hạn 25 giây mỗi giai đoạn. Compose chờ tổng cộng 45 giây trước khi buộc dừng.
   Readiness của Actuator đã có từ ADR-015 và chuyển sang từ chối lưu lượng khi đóng
   ứng dụng. Healthcheck nội bộ yêu cầu cả readiness cổng 8081 và truy vấn DB qua
   `/api/v1/health` cổng 8080. Gateway không công khai Actuator.
2. [Script](../../scripts/rolling_update.py) build một lần và ghim upstream vào các IP
   đang healthy. Mỗi vòng thêm một replica, chờ healthy, thay IP cũ bằng IP mới,
   kiểm cấu hình và [reload Nginx](https://nginx.org/en/docs/control.html).
3. Chờ worker cũ thoát, kiểm lại health qua gateway rồi mới dừng và xóa đúng container
   app đã rút. Trả upstream về DNS sau khi xác nhận toàn bộ nhóm mới.

## Phương án đã cân nhắc

Chỉ scale bằng Compose dễ đưa replica chưa sẵn sàng vào DNS. Dừng tất cả rồi dựng lại
làm gián đoạn dịch vụ. Một replica tạm cho phép duy trì số app phục vụ trong lúc đổi.

## Hệ quả

Chạy trên Linux containers, một mạng IPv4, đủ bộ nhớ và kết nối DB cho N+1 app.
Khi áp dụng cấu hình gateway mới lần đầu, triển khai Compose trong cửa sổ bảo trì
để nhận mount và entrypoint. Các lần đổi app sau đó dùng cùng tên project và cùng
môi trường. Không chạy đồng thời hai lần cập nhật hoặc đổi schema trong lúc thay app.

```sh
docker compose -p diagramio up --build --wait --scale app=2
# Lần phát hành app tiếp theo, sau khi cập nhật mã nguồn
python scripts/rolling_update.py --project diagramio
```

Nếu readiness hoặc reload lỗi, script thoát trước khi dừng replica đang thay.
Đối chiếu `docker compose -p diagramio ps -a`, log và nội dung
`docker compose -p diagramio exec -T gateway cat /var/run/app.inc`.
Giữ các IP đang phục vụ. Khắc phục app lỗi, kiểm tra mọi replica healthy rồi khởi động
lại gateway trong cửa sổ bảo trì để trả về DNS và xác minh health trước khi thử lại.
Không khởi động lại gateway giữa lượt thay vì danh sách IP tạm nằm trên tmpfs.

## Kiểm chứng

[Notebook](../../notebooks/diagramio-deploy.ipynb) ngày 14/12/2026, cùng môi trường
loopback với ADR-001. Bốn client GET sơ đồ public trong lúc hàm `roll` thay hai JVM
bằng hai JVM mới cùng JAR. Cả hai JVM cũ ghi `Graceful shutdown complete`.

| Chính sách client | GET trả 200 | HTTP 5xx | Lỗi kết nối ban đầu | GET thất bại cuối cùng |
|---|---:|---:|---:|---:|
| Không thử lại, lượt 1 | 31.825 | 0 | 1 | 1 |
| Không thử lại, lượt 2 | 29.983 | 0 | 4 | 4 |
| Thử lại một lần khi GET gặp ConnectionError | 27.275 | 0 | 1 | 0 |

Lượt cuối dài 43,09 giây, 632,9 GET/s, p95 10,82 ms tính cả thử lại. Không thử lại
HTTP 5xx. Đạt tiêu chí 0 lỗi 5xx cho GET nhưng client vẫn có thể gặp ngắt kết nối.
Trên Windows, lab gọi System.exit để chạy shutdown hook. Chưa đo SIGTERM, DNS và
việc đổi container trên Docker Engine. Test thứ tự và lỗi bằng `python scripts/test_rolling_update.py`.
