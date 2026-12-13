# ADR-017: Ghi quyết định kiến trúc bằng ADR trong repo, kiểm cấu trúc bằng CI

- **Trạng thái:** Accepted
- **Người phụ trách:** C
- **Mục PLAN:** 17 (tầng 0, P0)
- **Phụ thuộc:** không
- **Cờ:** không có

## Bối cảnh

Pha 2 chia cho ba người làm song song (A: triển khai và hạ tầng, B: dữ liệu và đường ghi,
C: đường đọc, cache, phiên và quan sát). Trước ADR này:

- `PLAN.md` và `CHECKLIST.md` là backlog: ghi *làm gì*, không ghi *vì sao*, phương án nào bị loại
  và đánh đổi gì. Khi số đo bác bỏ một giả thuyết (vd. cache không giảm p95), không có chỗ ghi lại.
- Một số quyết định đã thực hiện nhưng chưa được ghi nhận ở đâu, có cái còn mâu thuẫn với
  `AGENTS.md` (frontend trong `web/`, xem ADR-021).
- Ba quyết định phải chốt trước khi làm: đổi hợp đồng phân trang (mục 4), cache token chia sẻ
  (mục 7) và cộng tác thời gian thực (mục 20).
- Mỗi người cần một nơi riêng để ghi kết quả đo, không phải sửa chung một file lớn.

## Quyết định

1. **Một file cho mỗi quyết định** trong `docs/adr/NNN-ten-ngan.md`, viết tiếng Việt, theo mẫu
   [`000-template.md`](000-template.md) (MADR rút gọn). Năm mục bắt buộc, đúng thứ tự:
   Bối cảnh, Quyết định, Phương án đã cân nhắc, Hệ quả, Kiểm chứng.
2. **Số ADR trùng số mục trong `PLAN.md`** (001–020), vì cả nhóm đã gọi việc theo số này.
   Quyết định ngoài danh sách PLAN lấy số kế tiếp từ 021. Không dùng lại số đã cấp.
3. **Trạng thái** (giá trị tiếng Anh để script kiểm được):
   - `Proposed`: đang soạn hoặc chờ chốt; có thể đã có code sau cờ.
   - `Accepted`: đã chốt và mục Kiểm chứng đã có kết quả (số đo hoặc test tự động).
     Quyết định "không làm" (vd. không cache token chia sẻ vì DB đủ nhanh) cũng là `Accepted`.
   - `Rejected`: đề xuất bị bác, giữ file để không bàn lại từ đầu.
   - `Superseded by ADR-NNN`: bị thay bởi ADR khác.
   - `Deprecated`: không còn áp dụng, không có ADR thay.
4. **Bản tóm tắt** là bảng trong [`README.md`](README.md). Tiêu đề, trạng thái và người phụ trách
   trong bảng phải khớp với file chi tiết. Mỗi người chỉ sửa file và dòng bảng của mình.
5. **Bất biến sau khi Accepted:** không sửa nội dung mục Quyết định. Muốn đổi thì viết ADR mới
   và đánh ADR cũ là `Superseded by ADR-NNN`. Vẫn được bổ sung số đo vào Kiểm chứng, sửa liên kết,
   sửa chính tả.
6. **CI kiểm cấu trúc** bằng [`scripts/check_adr.py`](../../scripts/check_adr.py) (chỉ dùng thư viện
   chuẩn Python), job `adr` trong `.github/workflows/ci.yml`. Script báo lỗi khi:
   - tên file không đúng dạng `NNN-ten-ngan.md` hoặc trùng số;
   - dòng tiêu đề không phải `# ADR-NNN: ...` khớp số trong tên file;
   - thiếu trường Trạng thái, Người phụ trách, hoặc trạng thái không hợp lệ;
   - thiếu hoặc sai thứ tự năm mục bắt buộc;
   - ADR `Accepted` để trống, hoặc còn dấu "chưa viết" của file khung, ở mục Quyết định hoặc Kiểm chứng;
   - nhắc tới một số ADR không có file;
   - bảng README thiếu ADR, thừa dòng, hoặc lệch tiêu đề, trạng thái, người phụ trách.
7. **Khi nào cần ADR:** thay đổi ảnh hưởng thuộc tính chất lượng, hợp đồng API, schema, hạ tầng
   triển khai, hoặc khó đảo ngược. Sửa lỗi nhỏ và refactor cục bộ thì không cần.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| ADR trong repo, số theo PLAN, kiểm bằng script | Review cùng PR với code; số khớp cách nhóm đang gọi việc; không thêm công cụ | Số không theo thứ tự thời gian | Chọn |
| Chỉ dùng `PLAN.md` / `CHECKLIST.md` | Không thêm file | Không có lý do, phương án bị loại, số đo; một file chung dễ conflict | Loại |
| Đánh số liên tục theo thời gian (0001, 0002...) | Quy ước ADR phổ biến | Mất liên kết trực tiếp "ADR-012 = mục 12" mà PLAN đang dùng | Loại |
| `adr-tools` hoặc log4brains | Có sẵn lệnh tạo và trang web | Thêm phụ thuộc bash/Node; định dạng tiếng Anh; không kiểm được quy tắc riêng (Kiểm chứng phải có kết quả) | Loại |
| GitHub Wiki | Sửa nhanh trên web | Không đi cùng commit code, không review trong PR, không kiểm bằng CI | Loại |

## Hệ quả

- **Tốt:** mỗi người có file riêng nên ít conflict; lý do và số đo nằm cạnh code; CI chặn ADR
  thiếu mục hoặc tóm tắt lệch chi tiết; quyết định "không làm" cũng được ghi lại có bằng chứng.
- **Xấu / đánh đổi:** số ADR không phản ánh thứ tự thời gian; mục 018 có hai người phụ trách
  chung một file; script chỉ kiểm hình thức, không kiểm nội dung có đúng hay không (việc của review).
- **Việc kéo theo:**
  - Tạo khung `Proposed` cho mọi mục 001–020 để A, B, C điền vào file của mình.
  - Ghi lại các quyết định đã thực hiện: ADR-021 đến ADR-025.
  - ADR-021 (frontend) cần cả nhóm chốt và cập nhật `AGENTS.md`.

## Kiểm chứng

- **Giả thuyết:** script phát hiện được mọi vi phạm ở mục Quyết định 6 và chạy xanh trên bộ ADR hiện có.
- **Cách đo:** chạy `python scripts/check_adr.py` trên `docs/adr/`, sau đó chạy lại trên các bản
  sao bị sửa lỗi có chủ đích (mỗi bản một lỗi).
- **Điều kiện đạt:** bộ ADR thật cho kết quả 0 lỗi; mỗi bản lỗi làm script thoát mã khác 0 và chỉ đúng lỗi.
- **Kết quả (Windows 11, Python 3.10.11):**

  | Trường hợp | Kết quả |
  |---|---|
  | Bộ ADR thật (000 + 25 ADR) | 0 lỗi, mã thoát 0 |
  | Thiếu mục "## Hệ quả" | Báo thiếu mục, mã thoát 1 |
  | Trạng thái `Done` | Báo trạng thái không hợp lệ, mã thoát 1 |
  | ADR `Accepted` còn dấu "chưa viết" trong Kiểm chứng | Báo lỗi, mã thoát 1 |
  | Trạng thái trong README lệch file | Báo lệch, mã thoát 1 |
  | Nhắc tới số ADR không có file (099) | Báo lỗi, mã thoát 1 |
  | Hai file cùng số 001 | Báo trùng số, mã thoát 1 |
