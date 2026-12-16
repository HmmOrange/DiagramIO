package com.diagramio.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.Map;
import java.util.SortedMap;
import java.util.TreeMap;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.boot.Banner;
import org.springframework.boot.WebApplicationType;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.context.properties.source.ConfigurationPropertySources;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.core.env.MapPropertySource;
import org.springframework.core.env.StandardEnvironment;
import org.springframework.core.env.SystemEnvironmentPropertySource;

class FeatureFlagsReporterTest {

    @Test
    void noFlagsSetReportsEmptyObjectMeaningAllDefaultsOff() {
        StandardEnvironment environment = environment(Map.of(), Map.of("app.rate-limit.auth.enabled", "true"));

        SortedMap<String, String> flags = FeatureFlagsReporter.collect(environment);

        assertThat(flags).isEmpty();
        assertThat(FeatureFlagsReporter.logLine(flags)).isEqualTo("Feature flags (app.features): {}");
    }

    @Test
    void listsOnlyKeysUnderAppFeaturesWithPrefixStripped() {
        StandardEnvironment environment = environment(Map.of(), Map.of(
                "app.features.etag.enabled", "true",
                "app.features.cache.mode", "caffeine",
                "app.rate-limit.auth.enabled", "true",
                "app.featuresx.other", "ignored"));

        assertThat(FeatureFlagsReporter.collect(environment))
                .containsExactly(Map.entry("cache.mode", "caffeine"), Map.entry("etag.enabled", "true"));
    }

    @Test
    void environmentVariableOverridesYamlValue() {
        StandardEnvironment environment = environment(
                Map.of("APP_FEATURES_ETAG_ENABLED", "true"),
                Map.of("app.features.etag.enabled", "false"));

        assertThat(FeatureFlagsReporter.collect(environment)).containsExactly(Map.entry("etag.enabled", "true"));
    }

    @Test
    void dashedYamlKeyAndDashlessEnvironmentVariableAreTheSameFlag() {
        StandardEnvironment environment = environment(
                Map.of("APP_FEATURES_DATA_SNAPSHOTDBCOPY", "true"),
                Map.of("app.features.data.snapshot-db-copy", "false"));

        assertThat(FeatureFlagsReporter.collect(environment))
                .containsExactly(Map.entry("data.snapshot-db-copy", "true"));
    }

    @Test
    void resolvesPlaceholdersInValues() {
        StandardEnvironment environment = environment(
                Map.of("ETAG_SWITCH", "true"),
                Map.of("app.features.etag.enabled", "${ETAG_SWITCH:false}"));

        assertThat(FeatureFlagsReporter.collect(environment)).containsExactly(Map.entry("etag.enabled", "true"));
    }

    @Test
    void logLineIsSortedJsonThatBenchMetaCanParse() {
        SortedMap<String, String> flags = new TreeMap<>(Map.of("etag.enabled", "true", "cache.mode", "off"));

        assertThat(FeatureFlagsReporter.logLine(flags))
                .isEqualTo("Feature flags (app.features): {\"cache.mode\":\"off\",\"etag.enabled\":\"true\"}");
    }

    @Test
    @ExtendWith(OutputCaptureExtension.class)
    void springBootApplicationLogsFlagsWhenReady(CapturedOutput output) {
        try (ConfigurableApplicationContext ignored = new SpringApplicationBuilder(FeatureFlagsConfig.class)
                .web(WebApplicationType.NONE)
                .bannerMode(Banner.Mode.OFF)
                .run("--app.features.etag.enabled=true", "--spring.main.log-startup-info=false")) {
            // Cờ đặt qua tham số, cộng các cờ mà application.yml khai báo sẵn (ADR-006, ADR-026, ADR-005)
            assertThat(output).contains("Feature flags (app.features): {\"cache.expireafteraccess\":\"10m\","
                    + "\"cache.maxsize\":\"64MB\",\"cache.mode\":\"off\",\"cache.ttl\":\"1h\","
                    + "\"data.snapshot-db-copy\":\"true\","
                    + "\"etag.enabled\":\"true\","
                    + "\"readmodel.access\":\"true\",\"readmodel.list\":\"true\",\"readmodel.versions\":\"true\"}");
        }
    }

    /** Môi trường giống app thật: biến môi trường ưu tiên hơn file cấu hình. */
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
