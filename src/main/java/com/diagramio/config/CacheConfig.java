package com.diagramio.config;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.ReadModelProperties;
import com.diagramio.infrastructure.diagram.CaffeineDiagramCacheStore;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.diagramio.infrastructure.diagram.DiagramCacheProperties;
import com.diagramio.infrastructure.diagram.DiagramCacheProperties.Mode;
import com.diagramio.infrastructure.diagram.DiagramCacheStore;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.diagram.RedisConnectionProperties;
import com.diagramio.infrastructure.diagram.RedisDiagramCacheStore;
import com.diagramio.infrastructure.diagram.TieredDiagramCacheStore;
import io.micrometer.core.instrument.FunctionCounter;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.binder.MeterBinder;
import io.micrometer.core.instrument.binder.cache.CaffeineCacheMetrics;
import java.util.function.Predicate;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.autoconfigure.condition.ConditionOutcome;
import org.springframework.boot.autoconfigure.condition.SpringBootCondition;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.ConditionContext;
import org.springframework.context.annotation.Conditional;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;
import org.springframework.core.type.AnnotatedTypeMetadata;

/**
 * Chọn {@link DiagramRepository} mà các domain service dùng (ADR-006) theo {@code app.features.cache.mode}:
 * <ul>
 *   <li>{@code off} (mặc định): dùng thẳng {@link DiagramRepositoryAdapter}, không tạo gì liên quan cache;</li>
 *   <li>{@code caffeine}: cache trong bộ nhớ từng instance ({@link CaffeineDiagramCacheStore});</li>
 *   <li>{@code redis}: cache dùng chung trong Redis ({@link RedisDiagramCacheStore});</li>
 *   <li>{@code tiered}: cả hai, bộ nhớ trước rồi Redis ({@link TieredDiagramCacheStore}).</li>
 * </ul>
 * Khi bật, bean {@code @Primary} {@link CachingDiagramRepository} bọc ngoài adapter, và metric gắn qua
 * {@link MeterBinder}.
 *
 * <p>Cache dựa vào {@code findAccessInfo} đọc projection nhẹ; nếu tắt {@code app.features.readmodel.access}
 * (ADR-026) thì mỗi lần đọc vẫn nạp cả data và cache không giúp được gì.
 */
@Configuration
@EnableConfigurationProperties({DiagramCacheProperties.class, RedisConnectionProperties.class})
public class CacheConfig {

    private static final Logger log = LoggerFactory.getLogger(CacheConfig.class);
    private static final String MODE = "app.features.cache.mode";

    @Bean
    @Conditional(LocalCacheEnabled.class)
    CaffeineDiagramCacheStore caffeineDiagramCacheStore(DiagramCacheProperties cache) {
        return new CaffeineDiagramCacheStore(cache.maxsize().toBytes(), cache.expireafteraccess());
    }

    @Bean(destroyMethod = "close")
    @Conditional(RedisCacheEnabled.class)
    RedisDiagramCacheStore redisDiagramCacheStore(RedisConnectionProperties redis, DiagramCacheProperties cache) {
        return new RedisDiagramCacheStore(redis.url(), redis.timeout(), cache.ttl());
    }

    @Bean
    @Primary
    @Conditional(CacheEnabled.class)
    CachingDiagramRepository cachingDiagramRepository(DiagramRepositoryAdapter adapter,
                                                      DiagramCacheProperties cache,
                                                      ObjectProvider<CaffeineDiagramCacheStore> local,
                                                      ObjectProvider<RedisDiagramCacheStore> redis,
                                                      ObjectProvider<ReadModelProperties> readModel) {
        readModel.ifAvailable(rm -> {
            if (!rm.access()) {
                log.warn("app.features.cache.mode={} đang bật nhưng app.features.readmodel.access=false: "
                        + "findAccessInfo sẽ nạp cả cột data mỗi lần đọc, làm cache mất tác dụng",
                        cache.mode().name().toLowerCase());
            }
        });
        CaffeineDiagramCacheStore near = local.getIfAvailable();
        RedisDiagramCacheStore shared = redis.getIfAvailable();
        DiagramCacheStore store = near != null && shared != null ? new TieredDiagramCacheStore(near, shared)
                : near != null ? near : shared;
        return new CachingDiagramRepository(adapter, store);
    }

    /**
     * Metric theo từng tầng, phân biệt bằng nhãn {@code layer="local|redis"}:
     * <ul>
     *   <li>{@code cache_gets_total{cache="diagram",layer,result="hit|miss"}} (cùng tên metric cache chuẩn của
     *       Micrometer). Ở chế độ {@code tiered}, lượt trượt tầng {@code local} mới hỏi tầng {@code redis}, nên
     *       lượt phải đọc CSDL là {@code miss} của tầng {@code redis};</li>
     *   <li>tầng local thêm {@code cache_evictions_total}, {@code cache_size} và
     *       {@code diagramio_cache_weight_bytes} (dung lượng ước lượng);</li>
     *   <li>tầng redis thêm {@code diagramio_cache_failures_total{kind="error|bypass"}}: lệnh Redis lỗi và lượt
     *       đọc bỏ qua Redis sau lỗi.</li>
     * </ul>
     */
    @Bean
    @Conditional(CacheEnabled.class)
    MeterBinder diagramCacheMetrics(ObjectProvider<CaffeineDiagramCacheStore> local,
                                    ObjectProvider<RedisDiagramCacheStore> redis) {
        return registry -> {
            local.ifAvailable(store -> {
                CaffeineCacheMetrics.monitor(registry, store.cache(), "diagram", "layer", "local");
                Gauge.builder("diagramio.cache.weight", store.cache(),
                                c -> c.policy().eviction().map(e -> (double) e.weightedSize().orElse(0)).orElse(0.0))
                        .baseUnit("bytes")
                        .tag("cache", "diagram").tag("layer", "local")
                        .description("Ước lượng byte đang nằm trong cache sơ đồ ở bộ nhớ instance (ADR-006)")
                        .register(registry);
            });
            redis.ifAvailable(store -> {
                FunctionCounter.builder("cache.gets", store, RedisDiagramCacheStore::hits)
                        .tag("cache", "diagram").tag("layer", "redis").tag("result", "hit")
                        .description("Lượt đọc sơ đồ tìm thấy trong Redis (ADR-006)").register(registry);
                FunctionCounter.builder("cache.gets", store, RedisDiagramCacheStore::misses)
                        .tag("cache", "diagram").tag("layer", "redis").tag("result", "miss")
                        .description("Lượt đọc sơ đồ không có trong Redis (ADR-006)").register(registry);
                FunctionCounter.builder("diagramio.cache.failures", store, RedisDiagramCacheStore::errors)
                        .tag("cache", "diagram").tag("layer", "redis").tag("kind", "error")
                        .description("Lệnh Redis lỗi; request đọc CSDL thay thế (ADR-006)").register(registry);
                FunctionCounter.builder("diagramio.cache.failures", store, RedisDiagramCacheStore::bypassed)
                        .tag("cache", "diagram").tag("layer", "redis").tag("kind", "bypass")
                        .description("Lượt đọc bỏ qua Redis vì vừa có lỗi (ADR-006)").register(registry);
            });
        };
    }

    /** Điều kiện theo {@code app.features.cache.mode}; giá trị sai để {@link DiagramCacheProperties} báo lỗi. */
    abstract static class ModeCondition extends SpringBootCondition {

        private final Predicate<Mode> test;

        ModeCondition(Predicate<Mode> test) {
            this.test = test;
        }

        @Override
        public ConditionOutcome getMatchOutcome(ConditionContext context, AnnotatedTypeMetadata metadata) {
            Mode mode;
            try {
                mode = Binder.get(context.getEnvironment()).bind(MODE, Mode.class).orElse(Mode.OFF);
            } catch (RuntimeException ex) {
                return ConditionOutcome.noMatch(MODE + " không hợp lệ");
            }
            return test.test(mode) ? ConditionOutcome.match(MODE + "=" + mode)
                    : ConditionOutcome.noMatch(MODE + "=" + mode);
        }
    }

    static final class CacheEnabled extends ModeCondition {
        CacheEnabled() {
            super(mode -> mode != Mode.OFF);
        }
    }

    static final class LocalCacheEnabled extends ModeCondition {
        LocalCacheEnabled() {
            super(Mode::usesLocal);
        }
    }

    static final class RedisCacheEnabled extends ModeCondition {
        RedisCacheEnabled() {
            super(Mode::usesRedis);
        }
    }
}
