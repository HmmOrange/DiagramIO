package com.diagramio.config;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.ReadModelProperties;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.diagramio.infrastructure.diagram.DiagramCacheProperties;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.binder.MeterBinder;
import io.micrometer.core.instrument.binder.cache.CaffeineCacheMetrics;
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
 * (mặc định) dùng thẳng {@link DiagramRepositoryAdapter}; khi {@code caffeine} đăng ký bean {@code @Primary}
 * {@link CachingDiagramRepository} bọc ngoài adapter và gắn metric qua {@link MeterBinder}.
 *
 * <p>Cache dựa vào {@code findAccessInfo} đọc projection nhẹ; nếu tắt {@code app.features.readmodel.access}
 * (ADR-026) thì mỗi lần đọc vẫn nạp cả data và cache không giúp được gì.
 */
@Configuration
@EnableConfigurationProperties(DiagramCacheProperties.class)
public class CacheConfig {

    private static final Logger log = LoggerFactory.getLogger(CacheConfig.class);

    @Bean
    @Primary
    @ConditionalOnProperty(name = "app.features.cache.mode", havingValue = "caffeine")
    CachingDiagramRepository cachingDiagramRepository(DiagramRepositoryAdapter adapter,
                                                      DiagramCacheProperties properties,
                                                      ObjectProvider<ReadModelProperties> readModel) {
        readModel.ifAvailable(rm -> {
            if (!rm.access()) {
                log.warn("app.features.cache.mode=caffeine đang bật nhưng app.features.readmodel.access=false: "
                        + "findAccessInfo sẽ nạp cả cột data mỗi lần đọc, làm cache mất tác dụng");
            }
        });
        return new CachingDiagramRepository(adapter, properties.maxsize().toBytes(), properties.expireafteraccess());
    }

    /**
     * Xuất {@code cache_gets_total{cache="diagram",result="hit|miss"}}, {@code cache_evictions_total},
     * {@code cache_size} của Micrometer, thêm {@code diagramio_cache_weight_bytes} để xem dung lượng đang chiếm.
     * Đăng ký qua {@link MeterBinder} để không kéo {@code MeterRegistry} khởi tạo sớm lúc tạo repository.
     */
    @Bean
    @ConditionalOnProperty(name = "app.features.cache.mode", havingValue = "caffeine")
    MeterBinder diagramCacheMetrics(CachingDiagramRepository caching) {
        return registry -> {
            CaffeineCacheMetrics.monitor(registry, caching.cache(), "diagram");
            Gauge.builder("diagramio.cache.weight", caching.cache(),
                            cache -> cache.policy().eviction().map(e -> (double) e.weightedSize().orElse(0)).orElse(0.0))
                    .baseUnit("bytes")
                    .tag("cache", "diagram")
                    .description("Ước lượng byte đang nằm trong cache sơ đồ (ADR-006)")
                    .register(registry);
        };
    }
}
