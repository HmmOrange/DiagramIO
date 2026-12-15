package com.diagramio.infrastructure.diagram;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;
import org.springframework.util.unit.DataSize;

/**
 * Cờ cache sơ đồ (ADR-006, quy ước ADR-016), đọc từ {@code app.features.cache.*}.
 *
 * @param mode              {@code off} (mặc định, như trước khi có cache) hoặc {@code caffeine} (cache trong từng
 *                          instance). Đổi bằng {@code APP_FEATURES_CACHE_MODE}. Giá trị khác làm app không khởi động.
 * @param maxsize           dung lượng tối đa của cache mỗi instance, ước theo byte của JSON
 *                          ({@code APP_FEATURES_CACHE_MAXSIZE}, vd. {@code 64MB})
 * @param expireafteraccess entry không được đọc trong khoảng này thì bị bỏ ({@code APP_FEATURES_CACHE_EXPIREAFTERACCESS})
 */
@ConfigurationProperties(prefix = "app.features.cache")
public record DiagramCacheProperties(
        @DefaultValue("off") Mode mode,
        @DefaultValue("64MB") DataSize maxsize,
        @DefaultValue("10m") Duration expireafteraccess) {

    public DiagramCacheProperties {
        if (mode == null) {
            throw new IllegalArgumentException("app.features.cache.mode must not be null");
        }
        if (mode != Mode.OFF) {
            if (maxsize == null || maxsize.toBytes() <= 0) {
                throw new IllegalArgumentException("app.features.cache.maxsize must be positive when cache is enabled");
            }
            if (expireafteraccess == null || expireafteraccess.isZero() || expireafteraccess.isNegative()) {
                throw new IllegalArgumentException(
                        "app.features.cache.expireafteraccess must be positive when cache is enabled");
            }
        }
    }

    public enum Mode {
        OFF,
        CAFFEINE
    }
}
