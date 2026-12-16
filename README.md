# DiagramIO - Hệ thống vẽ sơ đồ UML và ERD trực tuyến

Môn Kiến trúc phần mềm - INT3105

- Nguyễn Chí Công - 23021481
- Lê Anh Duy - 23021501
- Đỗ Thành Đạt - 23021517

Ứng dụng vẽ và lưu trữ sơ đồ UML, ERD: quản lý sơ đồ, lưu và khôi phục phiên bản, chia sẻ qua link với quyền xem hoặc sửa.

> Repo này phát triển tiếp Phase 2, dựa trên Phase 1 từ [Phamminh161005/DiagramIO](https://github.com/Phamminh161005/DiagramIO).

---

## 1. Bài toán và nghiệp vụ

Sinh viên công nghệ thường xuyên vẽ sơ đồ UML và ERD khi làm đồ án, cần lưu lại lịch sử chỉnh sửa và chia sẻ cho người khác xem hoặc cùng sửa. Hệ thống có ba nhóm người dùng:

- **Khách (chưa đăng nhập):** xem sơ đồ công khai; đăng ký tài khoản.
- **Người có link chia sẻ:** không cần tài khoản. Link `view` cho xem sơ đồ và lịch sử phiên bản; link `edit` cho sửa thêm sơ đồ, lưu và khôi phục phiên bản.
- **Người dùng đã đăng nhập:** tạo, sửa, xóa sơ đồ của mình; quản lý phiên bản, link chia sẻ và trạng thái công khai.

## 2. Các vấn đề và cải tiến ở Phase 2


| Vấn đề ở Phase 1                                                                                               | Cải tiến ở Phase 2                                                                                                                                                                                                  |
|----------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Chỉ triển khai được một instance backend duy nhất                                                              | Triển khai Horizontal Scaling với Nginx đóng vai trò Reverse Proxy & Load Balancer để điều phối tải giữa nhiều instance ứng dụng                                                                                    |
| Phải tạm dừng toàn bộ hệ thống mỗi khi cập nhật phiên bản                                                      | Thực hiện Zero-Downtime Deployment thông qua cơ chế Rolling Update, kết hợp kỹ thuật Graceful Shutdown để hoàn tất trọn vẹn các request đang xử lý                                                                  |
| Các truy vấn lấy danh sách và kiểm tra quyền phải tải toàn bộ dữ liệu trong khi nhiều data không dùng tới      | Tối ưu hóa truy xuất dữ liệu bằng kỹ thuật Query Projection, bổ sung Composite Index đồng thời Pagination cho lịch sử phiên bản                                                                                     |
| Thao tác lưu và khôi phục phiên bản phải luân chuyển dữ liệu qua tầng ứng dụng trong thời gian giữ khóa (lock) | Tận dụng cơ chế In-Database Zero-Copy bằng cách sao chép trực tiếp dữ liệu JSONB ngay trong PostgreSQL, loại bỏ chi phí tuần tự hóa và luân chuyển dữ liệu qua tầng ứng dụng trong lúc giữ khóa                     |
| Mỗi lượt xem sơ đồ đều truy xuất toàn bộ nội dung trực tiếp từ cơ sở dữ liệu                                   | Tích hợp mẫu thiết kế Cache-Aside với kiến trúc bộ nhớ đệm đa tầng linh hoạt (Caffeine ở tầng ứng dụng, Redis ở tầng phân tán)                                                                                      |
| Các response chứa dữ liệu sơ đồ dung lượng lớn chưa được nén                                                   | Áp dụng kỹ thuật Payload Compression thông qua thuật toán Gzip ngay tại tầng Gateway cho các API trả về nội dung sơ đồ dung lượng lớn                                                                               |
| Hai request gửi đồng thời có thể sử dụng chung một refresh token                                               | Đảm bảo tính toàn vẹn giao dịch theo cơ chế Optimistic Concurrency Control                                                                                                                                          |
| Lượng lớn request đăng nhập đồng thời gây cạn kiệt tài nguyên CPU do chi phí băm mật khẩu                      | Thiết lập hàng rào phòng thủ nhiều lớp (Defense-in-Depth) với cơ chế giới hạn lưu lượng (Rate Limiting) từ Nginx đến ứng dụng, kết hợp mẫu thiết kế Bulkhead nhằm cô lập và giới hạn số tác vụ băm BCrypt đồng thời |
| Các request có kích thước body vượt ngưỡng vẫn đọc và phân tích JSON                                           | Áp dụng nguyên lý Fail-Fast ở cả biên mạng (Nginx) và tầng ứng dụng để kiểm tra kích thước payload, từ chối sớm                                                                                                     |
| Có mật khẩu mặc định và tài khoản mẫu, database mở cổng ra ngoài                                               | Bắt buộc khai báo secret, khóa tài khoản mẫu, tách quyền database, đóng cổng database ở production                                                                                                                  |
| Chưa thiết lập chính sách CORS cho các ứng dụng frontend chạy khác origin                                      | Siết chặt kiểm soát truy cập chéo nguồn theo chiến lược Strict Allowlist cho chính sách CORS, chỉ cấp phép kết nối từ các tên miền frontend được định danh                                                          |
| Hệ thống chỉ có endpoint /health, thiếu cơ chế giám sát và thu thập chỉ số hiệu năng                           | Xây dựng kiến trúc quan sát hệ thống (Observability) với Spring Boot Actuator và Prometheus, tách biệt luồng thu thập chỉ số hiệu năng trên một cổng quản trị độc lập                                               |
| Khó cô lập và đo lường riêng lẻ tác động của từng kỹ thuật tối ưu                                              | Sử dụng mẫu thiết kế Feature Toggle cho phép bật/tắt độc lập từng cơ chế tối ưu                                                                                                                                     |
| Các quyết định thiết kế kiến trúc chưa được lưu trữ và hệ thống hóa                                            | Chuẩn hóa quy trình quản trị kiến trúc Architecture Decision Records (ADR) lưu trữ trực tiếp trong kho mã nguồn, kết hợp kiểm tra cấu trúc tự động trên pipeline CI                                                 |
| Chưa có phương án khôi phục cơ sở dữ liệu về một thời điểm cụ thể trong quá khứ                                | Hoàn thiện phương án khôi phục theo mốc thời gian (Point-in-Time Recovery - PITR) dựa trên cơ chế lưu trữ liên tục nhật ký giao dịch (WAL Archiving) kèm kịch bản phục hồi sẵn sàng kích hoạt                       |

---

## 3. Công nghệ và yêu cầu kỹ thuật

- **Backend:** Java 21, Spring Boot 3.4.5 (Web MVC, Validation, Security), Spring Data JPA, Flyway, JWT (jjwt), BCrypt, Bucket4j.
- **Frontend:** React 19, TypeScript, React Router 7, React Flow, Vite 7.
- **Database:** PostgreSQL 15.
- **Cache:** Caffeine, Redis 7.4.
- **Đóng gói và vận hành:** Docker, Docker Compose, Nginx, Prometheus, GitHub Actions.
- **Kiểm thử:** JUnit 5, Mockito, MockMvc, Testcontainers, ArchUnit, Vitest, Playwright.

---

## 4. Kiến trúc và tổ chức mã nguồn

Hệ thống là **monolith** chia theo tính năng: một ứng dụng, một database, mọi phụ thuộc hướng vào tầng nghiệp vụ. 

![alt text](docs/image.png)

---

## 5. Cách chạy

Cài [Docker Desktop](https://www.docker.com/products/docker-desktop/) và [Node.js](https://nodejs.org) 20.19 trở lên. Tại thư mục gốc của dự án, tạo file `.env`:

```bash
cp .env.example .env
openssl rand -hex 32              # chạy 4 lần, mỗi lần cho từng biến trong .env
```

Điền các giá trị vào trong file `.env`, rồi khởi động backend:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait
```

Khởi động frontend:

```bash
cd web
npm ci
npm run dev
```