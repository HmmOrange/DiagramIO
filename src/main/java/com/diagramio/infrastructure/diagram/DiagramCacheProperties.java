package com.diagramio.infrastructure.diagram;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;
import org.springframework.util.unit.DataSize;

/**
 * Cờ cache sơ đồ (ADR-006, quy ước ADR-016), đọc từ {@code app.features.cache.*}. Kết nối Redis nằm riêng ở
 * {@link RedisConnectionProperties} vì không phải cờ đo và có thể chứa mật khẩu (dòng log cờ in mọi khóa ở đây).
 *
 * @param mode              nơi giữ cache, xem {@link Mode}. Đổi bằng {@code APP_FEATURES_CACHE_MODE}; giá trị khác
 *                          làm app không khởi động.
 * @param ttl               entry trong Redis tự hết hạn sau khoảng này ({@code APP_FEATURES_CACHE_TTL}); dung lượng
 *                          tối đa đặt ở chính Redis ({@code maxmemory})
 * @param maxsize           dung lượng tối đa của cache trong bộ nhớ mỗi instance, ước theo byte của JSON
 *                          ({@code APP_FEATURES_CACHE_MAXSIZE}, vd. {@code 64MB})
 * @param expireafteraccess entry trong bộ nhớ không được đọc trong khoảng này thì bị bỏ
 *                          ({@code APP_FEATURES_CACHE_EXPIREAFTERACCESS})
 */
@ConfigurationProperties(prefix = "app.features.cache")
public record DiagramCacheProperties(
        @DefaultValue("off") Mode mode,
        @DefaultValue("1h") Duration ttl,
        @DefaultValue("64MB") DataSize maxsize,
        @DefaultValue("10m") Duration expireafteraccess) {

    public DiagramCacheProperties {
        if (mode == null) {
            throw new IllegalArgumentException("app.features.cache.mode must not be null");
        }
        if (mode.usesRedis() && !positive(ttl)) {
            throw new IllegalArgumentException("app.features.cache.ttl must be positive when Redis cache is enabled");
        }
        if (mode.usesLocal()) {
            if (maxsize == null || maxsize.toBytes() <= 0) {
                throw new IllegalArgumentException(
                        "app.features.cache.maxsize must be positive when in-memory cache is enabled");
            }
            if (!positive(expireafteraccess)) {
                throw new IllegalArgumentException(
                        "app.features.cache.expireafteraccess must be positive when in-memory cache is enabled");
            }
        }
    }

    private static boolean positive(Duration value) {
        return value != null && value.toMillis() > 0;
    }

    public enum Mode {
        /** Không cache, như trước khi có ADR-006 (mặc định). */
        OFF(false, false),
        /** Cache trong bộ nhớ của từng instance. */
        CAFFEINE(true, false),
        /** Cache dùng chung mọi instance trong Redis. */
        REDIS(false, true),
        /** Hai tầng: bộ nhớ của instance trước, trượt thì hỏi Redis. */
        TIERED(true, true);

        private final boolean local;
        private final boolean redis;

        Mode(boolean local, boolean redis) {
            this.local = local;
            this.redis = redis;
        }

        public boolean usesLocal() {
            return local;
        }

        public boolean usesRedis() {
            return redis;
        }
    }
}
