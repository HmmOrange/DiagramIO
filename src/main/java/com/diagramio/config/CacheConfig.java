package com.diagramio.config;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.ReadModelProperties;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.diagramio.infrastructure.diagram.DiagramCacheProperties;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.diagram.RedisConnectionProperties;
import com.diagramio.infrastructure.diagram.RedisDiagramCacheStore;
import io.micrometer.core.instrument.FunctionCounter;
import io.micrometer.core.instrument.binder.MeterBinder;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;

/**
 * Chọn {@link DiagramRepository} mà các domain service dùng (ADR-006): khi {@code app.features.cache.mode=off}
 * (mặc định) dùng thẳng {@link DiagramRepositoryAdapter}; khi {@code redis} đăng ký bean {@code @Primary}
 * {@link CachingDiagramRepository} bọc ngoài adapter, lưu sơ đồ ở Redis, và gắn metric qua {@link MeterBinder}.
 *
 * <p>Cache dựa vào {@code findAccessInfo} đọc projection nhẹ; nếu tắt {@code app.features.readmodel.access}
 * (ADR-026) thì mỗi lần đọc vẫn nạp cả data và cache không giúp được gì.
 */
@Configuration
@EnableConfigurationProperties({DiagramCacheProperties.class, RedisConnectionProperties.class})
public class CacheConfig {

    private static final Logger log = LoggerFactory.getLogger(CacheConfig.class);
    private static final String MODE = "app.features.cache.mode";

    @Bean(destroyMethod = "close")
    @ConditionalOnProperty(name = MODE, havingValue = "redis")
    RedisDiagramCacheStore redisDiagramCacheStore(RedisConnectionProperties redis, DiagramCacheProperties cache) {
        return new RedisDiagramCacheStore(redis.url(), redis.timeout(), cache.ttl());
    }

    @Bean
    @Primary
    @ConditionalOnProperty(name = MODE, havingValue = "redis")
    CachingDiagramRepository cachingDiagramRepository(DiagramRepositoryAdapter adapter, RedisDiagramCacheStore store,
                                                      ObjectProvider<ReadModelProperties> readModel) {
        readModel.ifAvailable(rm -> {
            if (!rm.access()) {
                log.warn("app.features.cache.mode=redis đang bật nhưng app.features.readmodel.access=false: "
                        + "findAccessInfo sẽ nạp cả cột data mỗi lần đọc, làm cache mất tác dụng");
            }
        });
        return new CachingDiagramRepository(adapter, store);
    }

    /**
     * Xuất {@code cache_gets_total{cache="diagram",result="hit|miss"}} (cùng tên với metric cache chuẩn của
     * Micrometer) và {@code diagramio_cache_failures_total{cache="diagram",kind="error|bypass"}}: lệnh Redis lỗi và
     * lượt đọc bỏ qua Redis sau lỗi.
     */
    @Bean
    @ConditionalOnProperty(name = MODE, havingValue = "redis")
    MeterBinder diagramCacheMetrics(RedisDiagramCacheStore store) {
        return registry -> {
            FunctionCounter.builder("cache.gets", store, RedisDiagramCacheStore::hits)
                    .tag("cache", "diagram").tag("result", "hit")
                    .description("Lượt đọc sơ đồ tìm thấy trong Redis (ADR-006)").register(registry);
            FunctionCounter.builder("cache.gets", store, RedisDiagramCacheStore::misses)
                    .tag("cache", "diagram").tag("result", "miss")
                    .description("Lượt đọc sơ đồ không có trong Redis, phải đọc CSDL (ADR-006)").register(registry);
            FunctionCounter.builder("diagramio.cache.failures", store, RedisDiagramCacheStore::errors)
                    .tag("cache", "diagram").tag("kind", "error")
                    .description("Lệnh Redis lỗi; request đọc CSDL thay thế (ADR-006)").register(registry);
            FunctionCounter.builder("diagramio.cache.failures", store, RedisDiagramCacheStore::bypassed)
                    .tag("cache", "diagram").tag("kind", "bypass")
                    .description("Lượt đọc bỏ qua Redis vì vừa có lỗi (ADR-006)").register(registry);
        };
    }
}
