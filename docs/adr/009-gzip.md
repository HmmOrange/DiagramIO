# ADR-009: Gzip phản hồi

- **Trạng thái:** Accepted
- **Người phụ trách:** A
- **Mục PLAN:** 9 (tầng 3, P2)
- **Phụ thuộc:** ADR-016, ADR-001
- **Cờ:** Client chọn `Accept-Encoding: identity` hoặc `gzip` trên cùng một bản build.

## Bối cảnh

Một phản hồi có dữ liệu sơ đồ có thể chứa tới 2 MiB JSON. Nhiều node có các khóa giống
nhau nên có thể giảm số byte truyền nếu gateway còn đủ CPU.

## Quyết định

Nginx nén JSON ở mức 5, đặt ngưỡng 1024 byte khi biết Content-Length và thêm
`Vary: Accept-Encoding`. Spring tắt nén. [Cấu hình](../../gateway/limits.conf) chọn
đường dẫn chi tiết sơ đồ, chi tiết phiên bản, khôi phục và xem qua link chia sẻ.
Không nén request, đăng nhập, danh sách hay quản lý link.

Tạo phiên bản trả 201 theo hợp đồng. [Bộ lọc gzip của Nginx 1.30.9](https://raw.githubusercontent.com/nginx/nginx/release-1.30.9/src/http/modules/ngx_http_gzip_filter_module.c#L211-L219)
bỏ qua 201 ngay cả khi bật gzip cho location. Giữ nguyên 201 và dùng location mặc định.

## Phương án đã cân nhắc

- Nén tại Spring đòi hỏi từng replica dành CPU cho việc nén và chọn lọc endpoint.
- Nén mọi JSON ở gateway cũng áp dụng cho phản hồi chứa thông tin xác thực. Chọn
  danh sách đường dẫn cụ thể thay vì bật trên toàn bộ API.

## Hệ quả

Gateway tốn thêm CPU. Đo lại khi thay đổi kích thước hoặc cấu trúc sơ đồ.
Không suy ra mức tiết kiệm tương tự cho ảnh, dữ liệu ít lặp hay thời gian toàn trang.

## Kiểm chứng

Ngày 14/12/2026, JAR Spring Boot 3.4.5 và Nginx 1.30.9 chạy cùng máy Windows.
[Notebook](../../notebooks/diagramio-deploy.ipynb) đọc cùng sơ đồ public 3000 node,
làm nóng 5 GET rồi đo 120 GET mỗi chế độ. Đo body trước giải nén và tổng thời gian CPU
user + system của master và worker, không tính CPU của client.

| Accept-Encoding | Byte mỗi phản hồi | CPU Nginx cho 120 GET |
|---|---:|---:|
| identity | 231012 | 187,50 ms |
| gzip | 18187 | 265,62 ms |

Body giảm 92,1%, chi phí CPU tăng khoảng 0,65 ms/GET trong lượt đo này.
Nội dung sau giải nén khớp từng byte. Đã kiểm tra nén khi cập nhật, đọc phiên bản,
restore và đọc qua link. Login, danh sách public, danh sách phiên bản, quản lý link
và phản hồi tạo phiên bản 201 đều không có Content-Encoding.
