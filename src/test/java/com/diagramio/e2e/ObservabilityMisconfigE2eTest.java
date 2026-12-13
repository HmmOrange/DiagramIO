package com.diagramio.e2e;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.autoconfigure.actuate.observability.AutoConfigureObservability;
import org.springframework.boot.test.web.server.LocalManagementPort;
import org.springframework.test.context.TestPropertySource;

/**
 * ADR-015: lỡ cấu hình mở mọi endpoint actuator ({@code include=*}) thì chỉ {@code health} và
 * {@code prometheus} đọc được; mọi endpoint khác trả 403, kể cả với user đã đăng nhập (ai cũng tự đăng ký được).
 */
@AutoConfigureObservability
@TestPropertySource(properties = "management.endpoints.web.exposure.include=*")
class ObservabilityMisconfigE2eTest extends E2eTestBase {

    @LocalManagementPort
    int managementPort;

    private Res management(String path, Actor actor) {
        return get("http://localhost:" + managementPort + path).as(actor).header("Accept", "*/*").send();
    }

    @Test
    void onlyHealthAndPrometheusAreOpenWhenEverythingIsExposed() {
        Actor user = registerAndLogin();
        for (Actor actor : new Actor[] {Actor.anonymous(), user}) {
            assertStatus(management("/actuator/health", actor), 200);
            assertStatus(management("/actuator/prometheus", actor), 200);
            for (String path : new String[] {"/actuator", "/actuator/env", "/actuator/heapdump",
                    "/actuator/threaddump", "/actuator/configprops", "/actuator/beans", "/actuator/loggers",
                    "/actuator/mappings", "/actuator/metrics", "/actuator/info"}) {
                Res r = management(path, actor);
                assertThat(r.status()).as("%s as %s: %s", path, actor.userId() == null ? "anonymous" : "user",
                        r.body()).isEqualTo(403);
                assertThat(r.body()).isEmpty();
            }
        }
    }
}
