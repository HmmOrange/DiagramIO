package com.diagramio.infrastructure.diagram;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/**
 * Kết nối Redis cho cache sơ đồ (ADR-006), đọc từ {@code app.cache.redis.*}; chỉ dùng khi
 * {@code app.features.cache.mode=redis}.
 *
 * @param url     vd. {@code redis://redis:6379} hoặc {@code redis://:mật-khẩu@redis:6379} ({@code APP_CACHE_REDIS_URL})
 * @param timeout thời gian tối đa cho kết nối và mỗi lệnh; quá thì coi như miss và đọc CSDL
 *                ({@code APP_CACHE_REDIS_TIMEOUT})
 */
@ConfigurationProperties(prefix = "app.cache.redis")
public record RedisConnectionProperties(
        @DefaultValue("redis://localhost:6379") String url,
        @DefaultValue("500ms") Duration timeout) {

    public RedisConnectionProperties {
        if (url == null || url.isBlank()) {
            throw new IllegalArgumentException("app.cache.redis.url must not be blank");
        }
        if (timeout == null || timeout.toMillis() <= 0) {
            throw new IllegalArgumentException("app.cache.redis.timeout must be positive");
        }
    }
}
