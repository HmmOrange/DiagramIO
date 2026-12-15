package com.diagramio.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.diagram.RedisDiagramCacheStore;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.binder.MeterBinder;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

/** Cờ app.features.cache.mode (ADR-006): chọn adapter thường hay adapter bọc cache Redis. */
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
                    MeterRegistry registry = new SimpleMeterRegistry();
                    context.getBean("diagramCacheMetrics", MeterBinder.class).bindTo(registry);
                    assertThat(registry.find("cache.gets").tag("cache", "diagram").meters()).hasSize(2);
                    assertThat(registry.find("diagramio.cache.failures").tag("cache", "diagram").meters()).hasSize(2);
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
        // caffeine chưa làm ở nhánh này: thà không khởi động còn hơn chạy đo mà tưởng đã bật cache
        runner.withPropertyValues("app.features.cache.mode=caffeine")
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
    }
}
