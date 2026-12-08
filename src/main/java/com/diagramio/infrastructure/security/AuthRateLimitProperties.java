package com.diagramio.infrastructure.security;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/** Cấu hình rate limit cho các endpoint auth đọc từ {@code app.rate-limit.auth.*}. */
@ConfigurationProperties(prefix = "app.rate-limit.auth")
public record AuthRateLimitProperties(
        @DefaultValue("true") boolean enabled,
        @DefaultValue("60") long windowSeconds,
        @DefaultValue("10000") int maxBuckets,
        @DefaultValue EndpointLimit login,
        @DefaultValue EndpointLimit register,
        @DefaultValue EndpointLimit refresh) {

    public AuthRateLimitProperties {
        windowSeconds = windowSeconds > 0 ? windowSeconds : 60;
        maxBuckets = maxBuckets > 0 ? maxBuckets : 10_000;
        login = login != null ? login : new EndpointLimit(20, 10);
        register = register != null ? register : new EndpointLimit(10, 5);
        refresh = refresh != null ? refresh : new EndpointLimit(30, 15);
    }

    public static AuthRateLimitProperties defaults() {
        return new AuthRateLimitProperties(true, 60, 10_000,
                new EndpointLimit(20, 10),
                new EndpointLimit(10, 5),
                new EndpointLimit(30, 15));
    }

    public record EndpointLimit(
            @DefaultValue("20") long ipLimit,
            @DefaultValue("10") long principalLimit) {

        public EndpointLimit {
            ipLimit = Math.max(1L, ipLimit);
            principalLimit = Math.max(1L, principalLimit);
        }
    }
}
