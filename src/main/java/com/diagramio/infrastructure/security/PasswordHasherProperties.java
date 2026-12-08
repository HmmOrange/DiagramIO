package com.diagramio.infrastructure.security;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/**
 * Cấu hình Bulkhead cho {@link BCryptPasswordHasher} đọc từ {@code app.security.bcrypt.*}.
 * {@code maxConcurrency <= 0} nghĩa là tự lấy theo số CPU core hiện có.
 */
@ConfigurationProperties(prefix = "app.security.bcrypt")
public record PasswordHasherProperties(
        @DefaultValue("0") int maxConcurrency,
        @DefaultValue("200") long acquireTimeoutMs,
        @DefaultValue("1") long retryAfterSeconds) {

    public int resolvedMaxConcurrency() {
        return maxConcurrency > 0 ? maxConcurrency : Math.max(1, Runtime.getRuntime().availableProcessors());
    }

    public long resolvedAcquireTimeoutMs() {
        return Math.max(0L, acquireTimeoutMs);
    }

    public long resolvedRetryAfterSeconds() {
        return Math.max(1L, retryAfterSeconds);
    }
}
