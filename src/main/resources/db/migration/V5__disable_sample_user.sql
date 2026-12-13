-- Giữ khóa ngoại của các sơ đồ cũ. Dấu ! không thể là một hash BCrypt hợp lệ.
UPDATE users
SET password_hash = '!', updated_at = CURRENT_TIMESTAMP
WHERE id = '11111111-1111-1111-1111-111111111111';

UPDATE refresh_tokens
SET revoked = TRUE
WHERE user_id = '11111111-1111-1111-1111-111111111111' AND NOT revoked;
