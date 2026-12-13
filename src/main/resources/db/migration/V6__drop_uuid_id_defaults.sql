-- Id do ứng dụng sinh (UUIDv7, xem IdGenerator), không còn do DB sinh UUIDv4.
-- Bỏ DEFAULT để một INSERT thiếu id báo lỗi ngay thay vì âm thầm sinh UUIDv4 lẫn vào chỉ mục khóa chính.
-- Dòng đã có giữ nguyên id cũ. Hoàn tác: ALTER COLUMN id SET DEFAULT gen_random_uuid().
ALTER TABLE users ALTER COLUMN id DROP DEFAULT;
ALTER TABLE diagrams ALTER COLUMN id DROP DEFAULT;
ALTER TABLE diagram_shares ALTER COLUMN id DROP DEFAULT;
ALTER TABLE diagram_versions ALTER COLUMN id DROP DEFAULT;
ALTER TABLE refresh_tokens ALTER COLUMN id DROP DEFAULT;
