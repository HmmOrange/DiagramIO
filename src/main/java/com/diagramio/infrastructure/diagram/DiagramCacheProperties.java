package com.diagramio.infrastructure.diagram;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/**
 * Cờ cache sơ đồ (ADR-006, quy ước ADR-016), đọc từ {@code app.features.cache.*}. Kết nối Redis nằm riêng ở
 * {@link RedisConnectionProperties} vì không phải cờ đo và có thể chứa mật khẩu (dòng log cờ in mọi khóa ở đây).
 *
 * @param mode {@code off} (mặc định, như trước khi có cache) hoặc {@code redis} (cache dùng chung mọi instance).
 *             Đổi bằng {@code APP_FEATURES_CACHE_MODE}. Giá trị khác làm app không khởi động.
 * @param ttl  entry trong Redis tự hết hạn sau khoảng này ({@code APP_FEATURES_CACHE_TTL}); dung lượng tối đa đặt
 *             ở chính Redis ({@code maxmemory}).
 */
@ConfigurationProperties(prefix = "app.features.cache")
public record DiagramCacheProperties(
        @DefaultValue("off") Mode mode,
        @DefaultValue("1h") Duration ttl) {

    public DiagramCacheProperties {
        if (mode == null) {
            throw new IllegalArgumentException("app.features.cache.mode must not be null");
        }
        if (mode != Mode.OFF && (ttl == null || ttl.toMillis() <= 0)) {
            throw new IllegalArgumentException("app.features.cache.ttl must be positive when cache is enabled");
        }
    }

    public enum Mode {
        OFF,
        REDIS
    }
}
