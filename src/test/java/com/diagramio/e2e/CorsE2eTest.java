package com.diagramio.e2e;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.test.context.TestPropertySource;

/** ADR-013: chỉ origin trong allowlist được gọi API từ origin khác; cùng origin luôn qua. */
@TestPropertySource(properties = "app.cors.allowed-origins=http://allowed.test")
class CorsE2eTest extends E2eTestBase {

    private static final String ALLOWED = "http://allowed.test";
    private static final String FOREIGN = "http://evil.test";

    private Res preflight(String origin, String method, String headers) {
        return method("OPTIONS", API + "/diagrams")
                .header("Origin", origin)
                .header("Access-Control-Request-Method", method)
                .header("Access-Control-Request-Headers", headers)
                .send();
    }

    @Test
    void preflightFromAllowedOriginPassesWithoutAuthentication() {
        Res r = preflight(ALLOWED, "POST", "authorization,content-type");
        assertStatus(r, 200);
        assertThat(r.header("Access-Control-Allow-Origin")).isEqualTo(ALLOWED);
        assertThat(r.header("Access-Control-Allow-Methods")).contains("POST");
        assertThat(r.header("Access-Control-Allow-Headers").toLowerCase())
                .contains("authorization", "content-type");
        assertThat(r.header("Access-Control-Allow-Credentials")).isNull();
    }

    @Test
    void preflightAllowsShareTokenHeader() {
        Res r = preflight(ALLOWED, "GET", "x-share-token");
        assertStatus(r, 200);
        assertThat(r.header("Access-Control-Allow-Headers").toLowerCase()).contains("x-share-token");
    }

    @Test
    void preflightFromForeignOriginIsRejected() {
        Res r = preflight(FOREIGN, "POST", "authorization,content-type");
        assertStatus(r, 403);
        assertThat(r.header("Access-Control-Allow-Origin")).isNull();
    }

    @Test
    void preflightWithUnlistedHeaderIsRejected() {
        Res r = preflight(ALLOWED, "POST", "x-custom");
        assertStatus(r, 403);
    }

    @Test
    void actualRequestFromAllowedOriginGetsAllowOriginHeader() {
        Res r = get(API + "/health").header("Origin", ALLOWED).send();
        assertStatus(r, 200);
        assertThat(r.header("Access-Control-Allow-Origin")).isEqualTo(ALLOWED);
        assertThat(r.headers("Vary")).anySatisfy(v -> assertThat(v).contains("Origin"));
    }

    @Test
    void actualRequestFromForeignOriginIsRejected() {
        Res r = get(API + "/health").header("Origin", FOREIGN).send();
        assertStatus(r, 403);
        assertThat(r.header("Access-Control-Allow-Origin")).isNull();
    }

    @Test
    void sameOriginRequestIsNotTreatedAsCors() {
        // Trình duyệt gửi Origin cả với POST cùng origin; khi đi qua gateway thì không bị chặn.
        Res r = post(API + "/auth/login").header("Origin", "http://localhost:" + port)
                .json(obj("email", "nobody@example.com", "password", PASSWORD)).send();
        assertThat(r.status()).isNotEqualTo(403);
        assertThat(r.header("Access-Control-Allow-Origin")).isNull();
    }
}
