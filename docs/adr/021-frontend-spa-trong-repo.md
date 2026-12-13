# ADR-021: Đưa frontend SPA vào phạm vi, đặt trong `web/` của cùng repo

- **Trạng thái:** Proposed
- **Người phụ trách:** Cả nhóm
- **Mục PLAN:** ngoài danh sách PLAN pha 2; ứng với H1 trong `CHECKLIST.md`
- **Phụ thuộc:** ADR-022
- **Cờ:** không có

## Bối cảnh

`AGENTS.md` (Project Scope) ghi "Do not implement frontend/canvas editing". Thực tế repo đã có
`web/` (React 19, Vite, React Router, `@xyflow/react`, client `openapi-fetch`), kèm CI riêng
(lint, typecheck, Vitest, build, Playwright trên Docker Compose). Theo `CHECKLIST.md` mục H1, chỉ ô
"đặt frontend trong `web/`" đã xong; các ô "nhóm chốt quyết định", "cập nhật `AGENTS.md`",
"cập nhật README và `docs/luong-nghiep-vu.md`" vẫn mở. Như vậy tài liệu hướng dẫn đang mâu thuẫn với code.

## Câu hỏi cần chốt

- [ ] Cả nhóm đồng ý đưa frontend vào pha hiện tại? Cộng tác thời gian thực (ADR-020) và xuất file vẫn ngoài phạm vi?
- [ ] Ai cập nhật `AGENTS.md` (Project Scope, Tech Stack), README và `docs/luong-nghiep-vu.md`?
- [ ] Ghi quy ước "đổi hợp đồng API thì sửa backend, `docs/openapi.yaml` và client trong cùng một PR" vào đâu?

## Quyết định

Đề xuất (chờ nhóm chốt):

- Frontend SPA thuộc phạm vi pha hiện tại, đặt trong `web/` của cùng repo (monorepo).
- Triển khai cùng origin với API: dev dùng Vite proxy `/api` → `127.0.0.1:8080`; prod đặt SPA sau
  cùng gateway với API (ADR-001), nên CORS chỉ cần cho dev (ADR-013).
- Access token giữ trong bộ nhớ, không dùng `localStorage`.
- Cộng tác thời gian thực, OAuth, khôi phục mật khẩu qua email vẫn ngoài phạm vi.

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| SPA trong `web/` cùng repo | Hợp đồng API, spec và client đổi trong một PR; CI chạy E2E trên Compose | Repo có hai hệ build (Maven, npm) | Đề xuất chọn |
| Repo frontend riêng | Tách quyền và CI | Hợp đồng dễ lệch, phải đồng bộ phiên bản spec giữa hai repo | Loại |
| Không làm frontend (giữ `AGENTS.md`) | Đúng phạm vi ban đầu | Không có client thật để kiểm hợp đồng API; bỏ phần đã làm | Loại |

## Hệ quả

- **Tốt:** API được kiểm bằng client thật; lỗi hợp đồng (409, `isPublic`, phân trang) lộ ra sớm.
- **Xấu / đánh đổi:** thêm bề mặt bảo mật phía trình duyệt (CSP, XSS) và thêm công việc bảo trì.
- **Việc kéo theo:** cập nhật `AGENTS.md`; thêm `web/Dockerfile` và cấu hình gateway phục vụ SPA (A, cùng ADR-001);
  single-flight refresh ở client để không kích hoạt nhầm phát hiện dùng lại token (ADR-010).

## Kiểm chứng

- **Giả thuyết:** SPA dùng được toàn bộ luồng chính qua API thật, không cần CORS.
- **Bằng chứng đã có:** job `web` trong `.github/workflows/ci.yml` chạy Playwright trên Docker Compose
  (đăng nhập/refresh, tạo và lưu sơ đồ, 409, link chia sẻ view/edit, link đã thu hồi, restore) và đã đạt
  trên commit `53623d8` và `c8249c8` theo `CHECKLIST.md` mục H9.
- **Còn thiếu để Accepted:** nhóm chốt các câu hỏi trên và `AGENTS.md` được cập nhật.
