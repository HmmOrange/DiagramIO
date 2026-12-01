package com.diagramio.domain.auth;

import java.time.Instant;
import java.util.Optional;

/** Cổng truy cập dữ liệu refresh token; tầng infrastructure cài đặt bằng JPA. */
public interface RefreshTokenRepository {

    Optional<RefreshToken> findByTokenHash(String tokenHash);

    /** Thu hồi token còn hiệu lực và trả về số dòng được cập nhật. */
    int revokeIfActive(String tokenHash, Instant now);

    RefreshToken save(RefreshToken refreshToken);
}
