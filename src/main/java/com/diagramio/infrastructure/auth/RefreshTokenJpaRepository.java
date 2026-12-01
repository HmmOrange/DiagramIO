package com.diagramio.infrastructure.auth;

import java.time.Instant;
import java.util.Optional;
import java.util.UUID;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface RefreshTokenJpaRepository extends JpaRepository<RefreshTokenEntity, UUID> {

    Optional<RefreshTokenEntity> findByTokenHash(String tokenHash);

    @Modifying(flushAutomatically = true, clearAutomatically = true)
    @Query("""
            UPDATE RefreshTokenEntity token SET token.revoked = true
            WHERE token.tokenHash = :hash AND token.revoked = false AND token.expiresAt > :now
            """)
    int revokeIfActive(@Param("hash") String tokenHash, @Param("now") Instant now);
}
