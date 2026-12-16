package com.diagramio.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.diagram.CaffeineDiagramCacheStore;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.diagram.RedisDiagramCacheStore;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.binder.MeterBinder;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

/** Cờ app.features.cache.mode (ADR-006): adapter thường, hay adapter bọc cache bộ nhớ, Redis, hoặc cả hai tầng. */
class CacheConfigTest {

    private final DiagramRepositoryAdapter adapter = mock(DiagramRepositoryAdapter.class);

    private final ApplicationContextRunner runner = new ApplicationContextRunner()
            .withUserConfiguration(CacheConfig.class)
            .withBean(DiagramRepositoryAdapter.class, () -> adapter);

    @Test
    void offByDefaultUsesTheAdapterDirectlyWithoutRedis() {
        runner.run(context -> {
            assertThat(context).hasNotFailed();
            assertThat(context.getBean(DiagramRepository.class)).isSameAs(adapter);
            assertThat(context.getBeansOfType(DiagramRepository.class)).hasSize(1);
            assertThat(context).doesNotHaveBean(RedisDiagramCacheStore.class);
            assertThat(context).doesNotHaveBean(CaffeineDiagramCacheStore.class);
            assertThat(context.getBeansOfType(MeterBinder.class)).isEmpty();
        });
    }

    @Test
    void redisWrapsTheAdapterAndStartsWithoutARunningRedis() {
        // Kết nối mở lần đầu khi cần: Redis chưa chạy thì app vẫn khởi động và đọc thẳng CSDL
        runner.withPropertyValues("app.features.cache.mode=redis", "app.cache.redis.url=redis://127.0.0.1:1")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context.getBean(DiagramRepository.class)).isInstanceOf(CachingDiagramRepository.class);
                    assertThat(context).hasSingleBean(RedisDiagramCacheStore.class);
                    assertThat(context).doesNotHaveBean(CaffeineDiagramCacheStore.class);
                    MeterRegistry registry = bindMetrics(context);
                    assertThat(registry.find("cache.gets").tag("cache", "diagram").tag("layer", "redis").meters())
                            .hasSize(2);
                    assertThat(registry.find("cache.gets").tag("layer", "local").meters()).isEmpty();
                    assertThat(registry.find("diagramio.cache.failures").tag("cache", "diagram").meters()).hasSize(2);
                });
    }

    @Test
    void caffeineWrapsTheAdapterWithoutRedis() {
        runner.withPropertyValues("app.features.cache.mode=caffeine")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context.getBean(DiagramRepository.class)).isInstanceOf(CachingDiagramRepository.class);
                    assertThat(context).hasSingleBean(CaffeineDiagramCacheStore.class);
                    assertThat(context).doesNotHaveBean(RedisDiagramCacheStore.class);
                    MeterRegistry registry = bindMetrics(context);
                    assertThat(registry.find("cache.gets").tag("cache", "diagram").tag("layer", "local").meters())
                            .hasSize(2);
                    assertThat(registry.find("diagramio.cache.weight").tag("layer", "local").gauge()).isNotNull();
                    assertThat(registry.find("diagramio.cache.failures").meters()).isEmpty();
                });
    }

    @Test
    void tieredUsesBothLayersAndExportsMetricsPerLayer() {
        runner.withPropertyValues("app.features.cache.mode=tiered", "app.cache.redis.url=redis://127.0.0.1:1")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context.getBean(DiagramRepository.class)).isInstanceOf(CachingDiagramRepository.class);
                    assertThat(context).hasSingleBean(CaffeineDiagramCacheStore.class);
                    assertThat(context).hasSingleBean(RedisDiagramCacheStore.class);
                    MeterRegistry registry = bindMetrics(context);
                    assertThat(registry.find("cache.gets").tag("layer", "local").meters()).hasSize(2);
                    assertThat(registry.find("cache.gets").tag("layer", "redis").meters()).hasSize(2);
                    assertThat(registry.find("diagramio.cache.failures").meters()).hasSize(2);
                });
    }

    @Test
    void environmentVariableStyleValueIsAccepted() {
        runner.withPropertyValues("app.features.cache.mode=REDIS")
                .run(context -> assertThat(context.getBean(DiagramRepository.class))
                        .isInstanceOf(CachingDiagramRepository.class));
    }

    @Test
    void unknownModeStopsStartup() {
        // Thà không khởi động còn hơn chạy đo mà tưởng đã bật cache
        runner.withPropertyValues("app.features.cache.mode=memcached")
                .run(context -> assertThat(context).hasFailed());
    }

    @Test
    void invalidRedisSettingsStopStartupWhenEnabled() {
        runner.withPropertyValues("app.features.cache.mode=redis", "app.features.cache.ttl=0s")
                .run(context -> assertThat(context).hasFailed());
        runner.withPropertyValues("app.features.cache.mode=redis", "app.cache.redis.url= ")
                .run(context -> assertThat(context).hasFailed());
        runner.withPropertyValues("app.features.cache.mode=redis", "app.cache.redis.timeout=0ms")
                .run(context -> assertThat(context).hasFailed());
        runner.withPropertyValues("app.features.cache.mode=tiered", "app.features.cache.ttl=0s")
                .run(context -> assertThat(context).hasFailed());
    }

    @Test
    void invalidInMemorySettingsStopStartupWhenEnabled() {
        runner.withPropertyValues("app.features.cache.mode=caffeine", "app.features.cache.maxsize=0B")
                .run(context -> assertThat(context).hasFailed());
        runner.withPropertyValues("app.features.cache.mode=tiered", "app.features.cache.expireafteraccess=0s")
                .run(context -> assertThat(context).hasFailed());
        // Thiết lập của tầng không dùng thì không bị kiểm
        runner.withPropertyValues("app.features.cache.mode=redis", "app.features.cache.maxsize=0B")
                .run(context -> assertThat(context).hasNotFailed());
    }

    private static MeterRegistry bindMetrics(org.springframework.context.ApplicationContext context) {
        MeterRegistry registry = new SimpleMeterRegistry();
        context.getBean("diagramCacheMetrics", MeterBinder.class).bindTo(registry);
        return registry;
    }
}
