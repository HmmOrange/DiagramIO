package com.diagramio.e2e;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.autoconfigure.actuate.observability.AutoConfigureObservability;
import org.springframework.boot.test.web.server.LocalManagementPort;

/**
 * Actuator + Prometheus (ADR-015): endpoint chỉ ở management port, không cần đăng nhập ở đó, không lộ ở port
 * chính, không mở endpoint nhạy cảm, và không có token nào lọt vào nhãn metric.
 *
 * <p>{@code @SpringBootTest} mặc định chỉ dùng registry trong bộ nhớ, không có endpoint {@code prometheus};
 * {@link AutoConfigureObservability} bật lại registry Prometheus như khi chạy thật.
 */
@AutoConfigureObservability
class ObservabilityE2eTest extends E2eTestBase {

    @LocalManagementPort
    int managementPort;

    private String management(String path) {
        return "http://localhost:" + managementPort + path;
    }

    private Res scrape() {
        return get(management("/actuator/prometheus")).header("Accept", "text/plain").send();
    }

    /** Metric được ghi khi request kết thúc, có thể sau khi client đã nhận phản hồi: chờ tối đa vài giây. */
    private String scrapeUntilContains(String... expected) {
        Instant deadline = Instant.now().plus(Duration.ofSeconds(10));
        Res r = scrape();
        while (!containsAll(r.body(), expected) && Instant.now().isBefore(deadline)) {
            try {
                Thread.sleep(100);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            }
            r = scrape();
        }
        assertStatus(r, 200);
        return r.body();
    }

    private static boolean containsAll(String body, String... expected) {
        for (String item : expected) {
            if (!body.contains(item)) {
                return false;
            }
        }
        return true;
    }

    @Test
    void managementPortIsSeparateFromApplicationPort() {
        assertThat(managementPort).isPositive().isNotEqualTo(port);
    }

    @Test
    void prometheusOnManagementPortNeedsNoLoginAndHasCoreMetrics() {
        assertStatus(get(API + "/health").send(), 200);

        Res r = scrape();
        assertStatus(r, 200);
        assertThat(r.header("Content-Type")).startsWith("text/plain");

        String body = scrapeUntilContains("uri=\"/api/v1/health\"");
        assertThat(body)
                .contains("http_server_requests_seconds_bucket")
                .contains("le=\"0.001\"")
                .contains("le=\"10.0\"")
                .contains("hikaricp_connections_active")
                .contains("jvm_memory_used_bytes")
                .contains("application=\"diagramio\"")
                // Cờ đọc nhẹ của ADR-026 luôn khai báo trong application.yml
                .contains("diagramio_feature_flag{")
                .contains("name=\"readmodel.access\"");
        // Bucket dày (percentiles-histogram), không phải vài mốc SLO thưa: cần độ phân giải cỡ ms cho ADR-008/006
        long buckets = body.lines()
                .filter(line -> line.startsWith("http_server_requests_seconds_bucket{"))
                .filter(line -> line.contains("uri=\"/api/v1/health\"") && line.contains("status=\"200\""))
                .count();
        assertThat(buckets).as("buckets per series").isGreaterThanOrEqualTo(40);
    }

    @Test
    void healthAndProbesOnManagementPortHideDetails() {
        Res health = get(management("/actuator/health")).send();
        assertStatus(health, 200);
        assertThat(health.json().path("status").asText()).isEqualTo("UP");
        assertThat(health.json().has("components")).isFalse();
        assertThat(health.json().has("details")).isFalse();

        assertStatus(get(management("/actuator/health/liveness")).send(), 200);
        assertStatus(get(management("/actuator/health/readiness")).send(), 200);
    }

    @Test
    void actuatorIsNotReachableOnApplicationPortEvenWhenLoggedIn() {
        Actor user = registerAndLogin();
        for (Actor actor : new Actor[] {Actor.anonymous(), user}) {
            for (String path : new String[] {"/actuator/prometheus", "/actuator/health", "/actuator"}) {
                Res r = get(path).as(actor).header("Accept", "*/*").send();
                assertThat(r.status()).as("%s on application port: %s", path, r.body()).isIn(401, 404);
                assertThat(r.body()).doesNotContain("jvm_").doesNotContain("http_server_requests");
            }
        }
    }

    @Test
    void sensitiveEndpointsAreNotExposedOnManagementPort() {
        Actor user = registerAndLogin();
        for (Actor actor : new Actor[] {Actor.anonymous(), user}) {
            for (String path : new String[] {"/actuator/metrics", "/actuator/env", "/actuator/configprops",
                    "/actuator/beans", "/actuator/heapdump", "/actuator/threaddump", "/actuator/loggers",
                    "/actuator/mappings"}) {
                Res r = get(management(path)).as(actor).header("Accept", "*/*").send();
                assertThat(r.status()).as("%s: %s", path, r.body()).isIn(401, 403, 404);
            }
        }
    }

    @Test
    void tokensNeverAppearInMetricLabels() {
        Actor owner = registerAndLogin();
        String diagramId = createDiagramId(owner);
        String shareToken = shareToken(owner, diagramId, "view");
        String unknownToken = UUID.randomUUID().toString().replace("-", "");

        assertStatus(get(API + "/shares/" + shareToken).send(), 200);
        assertStatus(get(API + "/shares/" + unknownToken).send(), 404);
        assertStatus(get(API + "/diagrams/" + diagramId).share(shareToken).send(), 200);
        assertStatus(post(API + "/auth/refresh-token")
                .json(obj("refreshToken", owner.refreshToken())).send(), 200);

        String body = scrapeUntilContains(
                "uri=\"/api/v1/shares/{token}\"",
                "uri=\"/api/v1/diagrams/{id}\"",
                "uri=\"/api/v1/auth/refresh-token\"");
        assertThat(body)
                .contains("uri=\"/api/v1/shares/{token}\"")
                .contains("uri=\"/api/v1/diagrams/{id}\"")
                .contains("uri=\"/api/v1/auth/refresh-token\"")
                .doesNotContain(shareToken)
                .doesNotContain(unknownToken)
                .doesNotContain(owner.accessToken())
                .doesNotContain(owner.refreshToken())
                .doesNotContain(diagramId);
    }
}
