package com.diagramio.config;

import static org.assertj.core.api.Assertions.assertThat;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.source.ConfigurationPropertySources;
import org.springframework.core.env.MapPropertySource;
import org.springframework.core.env.StandardEnvironment;
import org.springframework.core.env.SystemEnvironmentPropertySource;

class FeatureFlagsMetricsTest {

    @Test
    void eachEffectiveFlagBecomesOneGaugeWithValueOne() {
        StandardEnvironment environment = environment(
                Map.of("APP_FEATURES_READMODEL_ACCESS", "false"),
                Map.of("app.features.readmodel.access", "true",
                        "app.features.cache.mode", "caffeine",
                        "app.rate-limit.auth.enabled", "true"));
        SimpleMeterRegistry registry = new SimpleMeterRegistry();

        new FeatureFlagsMetrics(environment).bindTo(registry);

        assertThat(registry.find(FeatureFlagsMetrics.METRIC).gauges()).hasSize(2);
        // Biến môi trường thắng yml, giống dòng log của FeatureFlagsReporter
        Gauge access = registry.get(FeatureFlagsMetrics.METRIC).tag("name", "readmodel.access").gauge();
        assertThat(access.getId().getTag("value")).isEqualTo("false");
        assertThat(access.value()).isEqualTo(1.0);
        Gauge mode = registry.get(FeatureFlagsMetrics.METRIC).tag("name", "cache.mode").gauge();
        assertThat(mode.getId().getTag("value")).isEqualTo("caffeine");
        assertThat(mode.value()).isEqualTo(1.0);
    }

    @Test
    void noFlagsMeansNoGauges() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();

        new FeatureFlagsMetrics(environment(Map.of(), Map.of("app.rate-limit.auth.enabled", "true")))
                .bindTo(registry);

        assertThat(registry.find(FeatureFlagsMetrics.METRIC).gauges()).isEmpty();
    }

    private static StandardEnvironment environment(Map<String, Object> envVars, Map<String, Object> yaml) {
        StandardEnvironment environment = new StandardEnvironment();
        var sources = environment.getPropertySources();
        sources.remove(StandardEnvironment.SYSTEM_ENVIRONMENT_PROPERTY_SOURCE_NAME);
        sources.remove(StandardEnvironment.SYSTEM_PROPERTIES_PROPERTY_SOURCE_NAME);
        sources.addLast(new SystemEnvironmentPropertySource(
                StandardEnvironment.SYSTEM_ENVIRONMENT_PROPERTY_SOURCE_NAME, envVars));
        sources.addLast(new MapPropertySource("application.yml", yaml));
        ConfigurationPropertySources.attach(environment);
        return environment;
    }
}
