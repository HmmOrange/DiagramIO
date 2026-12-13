# ADR-022: OpenAPI sinh từ code là hợp đồng API, khóa bằng CI ở cả hai đầu

- **Trạng thái:** Accepted
- **Người phụ trách:** Cả nhóm
- **Mục PLAN:** ngoài danh sách PLAN pha 2; ứng với E1, H3, H9 trong `CHECKLIST.md`
- **Phụ thuộc:** không
- **Cờ:** không có

## Bối cảnh

Backend (springdoc) và frontend (`web/`) cùng dựa vào một hợp đồng API. Trước E1, `docs/openapi.yaml`
được sửa tay và lệch với code (thiếu `title` trong `required`, security của endpoint công khai sai).
Pha 2 có hai thay đổi hợp đồng sắp tới: `cursor` (ADR-004) và header ETag (ADR-008).

## Quyết định

- Nguồn sự thật là annotation trong code. `docs/openapi.yaml` là bản xuất từ `/v3/api-docs.yaml`
  (`springdoc.writer-with-order-by-keys: true` để thứ tự khóa ổn định), không sửa tay.
- `web/src/api/schema.d.ts` sinh từ `docs/openapi.yaml` bằng `npm run gen:api` (`openapi-typescript`);
  client dùng `openapi-fetch` với kiểu sinh ra.
- CI chặn lệch ở cả hai đầu: job `build` khởi động app, xuất spec rồi `git diff --exit-code docs/openapi.yaml`;
  job `web` chạy `gen:api` rồi `git diff --exit-code src/api/schema.d.ts`.
- Khi hai nhánh cùng sửa spec bị conflict thì sinh lại, không sửa tay phần conflict.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Code → spec → kiểu TS, CI kiểm cả hai | Không thể lệch mà CI xanh | CI phải khởi động app và Postgres | Chọn |
| Spec-first (viết YAML, sinh stub server) | Thiết kế hợp đồng trước | Viết lại controller hiện có; sinh code Spring khó đọc | Loại |
| Kiểu TS viết tay | Không cần công cụ | Lệch âm thầm khi backend đổi | Loại |

## Hệ quả

- **Tốt:** đổi hợp đồng lộ ra ngay trong PR; frontend bắt lỗi kiểu lúc build.
- **Xấu / đánh đổi:** mọi PR đổi annotation phải commit lại hai file sinh; job `build` chậm hơn.
- **Việc kéo theo:** B (cursor) và C (ETag, 304) phải sinh lại cả hai file trong PR của mình.

## Kiểm chứng

- Bước "Check generated OpenAPI" trong job `build` và bước "Check generated frontend API types"
  trong job `web` của `.github/workflows/ci.yml`.
- Theo `CHECKLIST.md` mục H9, job `web` có bước kiểm kiểu sinh đã đạt trên commit `c8249c8`.
