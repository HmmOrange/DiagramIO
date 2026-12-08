package com.diagramio.infrastructure.security;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.infrastructure.security.AuthRateLimitProperties.EndpointLimit;
import com.diagramio.infrastructure.security.AuthRateLimiter.AuthEndpoint;
import com.diagramio.infrastructure.security.AuthRateLimiter.RateLimitResult;
import org.junit.jupiter.api.Test;

class AuthRateLimiterTest {

    @Test
    void allowsUpToIpLimitThenRejectsWithRetryAfter() {
        AuthRateLimiter limiter = new AuthRateLimiter(new AuthRateLimitProperties(
                true, 60, 100,
                new EndpointLimit(2, 10),
                new EndpointLimit(5, 5),
                new EndpointLimit(5, 5)));

        assertThat(limiter.tryConsumeIp(AuthEndpoint.LOGIN, "10.0.0.1").allowed()).isTrue();
        assertThat(limiter.tryConsumeIp(AuthEndpoint.LOGIN, "10.0.0.1").allowed()).isTrue();

        RateLimitResult third = limiter.tryConsumeIp(AuthEndpoint.LOGIN, "10.0.0.1");
        assertThat(third.allowed()).isFalse();
        assertThat(third.retryAfterSeconds()).isGreaterThanOrEqualTo(1L);

        // IP khác không bị ảnh hưởng
        assertThat(limiter.tryConsumeIp(AuthEndpoint.LOGIN, "10.0.0.2").allowed()).isTrue();
    }

    @Test
    void enforcesPrincipalLimitIndependentlyPerEndpoint() {
        AuthRateLimiter limiter = new AuthRateLimiter(new AuthRateLimitProperties(
                true, 60, 100,
                new EndpointLimit(10, 2),
                new EndpointLimit(10, 1),
                new EndpointLimit(10, 2)));

        assertThat(limiter.tryConsumePrincipal(AuthEndpoint.LOGIN, "user@example.com").allowed()).isTrue();
        assertThat(limiter.tryConsumePrincipal(AuthEndpoint.LOGIN, "user@example.com").allowed()).isTrue();
        assertThat(limiter.tryConsumePrincipal(AuthEndpoint.LOGIN, "user@example.com").allowed()).isFalse();

        // Endpoint khác có bucket riêng
        assertThat(limiter.tryConsumePrincipal(AuthEndpoint.REGISTER, "user@example.com").allowed()).isTrue();
        assertThat(limiter.tryConsumePrincipal(AuthEndpoint.REGISTER, "user@example.com").allowed()).isFalse();
    }

    @Test
    void bypassesLimitsWhenDisabled() {
        AuthRateLimiter limiter = new AuthRateLimiter(new AuthRateLimitProperties(
                false, 60, 100,
                new EndpointLimit(1, 1),
                new EndpointLimit(1, 1),
                new EndpointLimit(1, 1)));

        for (int i = 0; i < 5; i++) {
            assertThat(limiter.tryConsumeIp(AuthEndpoint.LOGIN, "10.0.0.1").allowed()).isTrue();
            assertThat(limiter.tryConsumePrincipal(AuthEndpoint.LOGIN, "user@example.com").allowed()).isTrue();
        }
    }

    @Test
    void boundsBucketMapSizeUnderRandomKeys() {
        AuthRateLimiter limiter = new AuthRateLimiter(new AuthRateLimitProperties(
                true, 60, 5,
                new EndpointLimit(10, 10),
                new EndpointLimit(10, 10),
                new EndpointLimit(10, 10)));

        for (int i = 0; i < 20; i++) {
            assertThat(limiter.tryConsumeIp(AuthEndpoint.LOGIN, "10.0.0." + i).allowed()).isTrue();
        }

        assertThat(limiter.bucketCount()).isLessThanOrEqualTo(5);
    }
}
