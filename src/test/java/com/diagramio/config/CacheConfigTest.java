package com.diagramio.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import io.micrometer.core.instrument.binder.MeterBinder;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

/** Cờ app.features.cache.mode (ADR-006): chọn adapter thường hay adapter bọc cache. */
class CacheConfigTest {

    private final DiagramRepositoryAdapter adapter = mock(DiagramRepositoryAdapter.class);

    private final ApplicationContextRunner runner = new ApplicationContextRunner()
            .withUserConfiguration(CacheConfig.class)
            .withBean(DiagramRepositoryAdapter.class, () -> adapter);

    @Test
    void offByDefaultUsesTheAdapterDirectlyWithoutDuplicateBeans() {
        runner.run(context -> {
            assertThat(context).hasNotFailed();
            assertThat(context.getBean(DiagramRepository.class)).isSameAs(adapter);
            assertThat(context.getBeansOfType(DiagramRepository.class)).hasSize(1);
            assertThat(context.getBeansOfType(MeterBinder.class)).isEmpty();
        });
    }

    @Test
    void caffeineWrapsTheAdapterAndExposesMeterBinder() {
        runner.withPropertyValues("app.features.cache.mode=caffeine", "app.features.cache.maxsize=8MB")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context.getBean(DiagramRepository.class)).isInstanceOf(CachingDiagramRepository.class);
                    MeterBinder binder = context.getBean("diagramCacheMetrics", MeterBinder.class);
                    SimpleMeterRegistry registry = new SimpleMeterRegistry();
                    binder.bindTo(registry);
                    assertThat(registry.find("cache.gets").tag("cache", "diagram").meters()).isNotEmpty();
                    assertThat(registry.find("diagramio.cache.weight").tag("cache", "diagram").gauge()).isNotNull();
                });
    }

    @Test
    void environmentVariableStyleValueIsAccepted() {
        runner.withPropertyValues("app.features.cache.mode=CAFFEINE")
                .run(context -> assertThat(context.getBean(DiagramRepository.class))
                        .isInstanceOf(CachingDiagramRepository.class));
    }

    @Test
    void unknownModeStopsStartup() {
        // redis chưa làm: thà không khởi động còn hơn chạy đo mà tưởng đã bật cache
        runner.withPropertyValues("app.features.cache.mode=redis")
                .run(context -> assertThat(context).hasFailed());
    }

    @Test
    void nonPositiveMaxsizeOrExpireAfterAccessStopsStartupWhenEnabled() {
        runner.withPropertyValues("app.features.cache.mode=caffeine", "app.features.cache.maxsize=0B")
                .run(context -> assertThat(context).hasFailed());
        runner.withPropertyValues("app.features.cache.mode=caffeine", "app.features.cache.maxsize=-1MB")
                .run(context -> assertThat(context).hasFailed());
        runner.withPropertyValues("app.features.cache.mode=caffeine", "app.features.cache.expireafteraccess=0s")
                .run(context -> assertThat(context).hasFailed());
        runner.withPropertyValues("app.features.cache.mode=caffeine", "app.features.cache.expireafteraccess=-5m")
                .run(context -> assertThat(context).hasFailed());
    }
}
