-- Danh sách sơ đồ của một người: lọc theo owner_id, sắp xếp mới sửa trước, phân trang.
-- Index này cho Postgres đọc đúng thứ tự cần và dừng sau một trang, không phải sắp xếp lại.
CREATE INDEX idx_diagrams_owner_updated ON diagrams (owner_id, updated_at DESC, id);

-- Cột đầu của index mới cũng là owner_id nên idx_diagrams_owner đã thừa.
DROP INDEX idx_diagrams_owner;
