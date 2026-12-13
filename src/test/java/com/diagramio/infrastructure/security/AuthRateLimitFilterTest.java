package com.diagramio.infrastructure.security;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.infrastructure.security.AuthRateLimitProperties.EndpointLimit;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.FilterChain;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

class AuthRateLimitFilterTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void blocksLoginWhenIpLimitExceededAndSetsRetryAfter() throws Exception {
        AuthRateLimitFilter filter = newFilter(new AuthRateLimitProperties(
                true, 60, 100,
                new EndpointLimit(2, 10),
                new EndpointLimit(10, 10),
                new EndpointLimit(10, 10)));
        AtomicInteger passed = new AtomicInteger();

        for (int i = 0; i < 2; i++) {
            MockHttpServletResponse res = run(filter, postJson("/api/v1/auth/login", "10.0.0.1",
                    "{\"email\":\"u" + i + "@test.com\",\"password\":\"secret123\"}"), passed);
            assertThat(res.getStatus()).isEqualTo(200);
        }

        MockHttpServletResponse blocked = run(filter, postJson("/api/v1/auth/login", "10.0.0.1",
                "{\"email\":\"u3@test.com\",\"password\":\"secret123\"}"), passed);
        assertThat(blocked.getStatus()).isEqualTo(429);
        assertThat(Long.parseLong(blocked.getHeader(HttpHeaders.RETRY_AFTER))).isGreaterThanOrEqualTo(1L);
        assertThat(passed.get()).isEqualTo(2);
    }

    @Test
    void blocksLoginWhenPrincipalLimitExceededAcrossDifferentIps() throws Exception {
        AuthRateLimitFilter filter = newFilter(new AuthRateLimitProperties(
                true, 60, 100,
                new EndpointLimit(10, 2),
                new EndpointLimit(10, 10),
                new EndpointLimit(10, 10)));
        AtomicInteger passed = new AtomicInteger();

        assertThat(run(filter, postJson("/api/v1/auth/login", "10.0.0.1",
                "{\"email\":\"Victim@Test.com\",\"password\":\"secret123\"}"), passed).getStatus()).isEqualTo(200);
        assertThat(run(filter, postJson("/api/v1/auth/login", "10.0.0.2",
                "{\"email\":\"  victim@test.com \",\"password\":\"secret123\"}"), passed).getStatus()).isEqualTo(200);

        MockHttpServletResponse blocked = run(filter, postJson("/api/v1/auth/login", "10.0.0.3",
                "{\"email\":\"victim@test.com\",\"password\":\"secret123\"}"), passed);
        assertThat(blocked.getStatus()).isEqualTo(429);
        assertThat(Long.parseLong(blocked.getHeader(HttpHeaders.RETRY_AFTER))).isGreaterThanOrEqualTo(1L);
        assertThat(passed.get()).isEqualTo(2);
    }

    @Test
    void preservesRequestBodyStreamForDownstreamController() throws Exception {
        AuthRateLimitFilter filter = newFilter(AuthRateLimitProperties.defaults());
        String payload = "{\"refreshToken\":\"raw-token-value-123\"}";
        MockHttpServletRequest req = postJson("/api/v1/auth/refresh-token", "10.0.0.5", payload);
        MockHttpServletResponse res = new MockHttpServletResponse();
        AtomicReference<String> seenBody = new AtomicReference<>();

        FilterChain chain = (request, response) ->
                seenBody.set(new String(request.getInputStream().readAllBytes(), StandardCharsets.UTF_8));
        filter.doFilter(req, res, chain);

        assertThat(res.getStatus()).isEqualTo(200);
        assertThat(seenBody.get()).isEqualTo(payload);
    }

    @Test
    void malformedJsonStillAppliesIpLimitAndPassesThroughWhenUnderLimit() throws Exception {
        AuthRateLimitFilter filter = newFilter(new AuthRateLimitProperties(
                true, 60, 100,
                new EndpointLimit(10, 10),
                new EndpointLimit(1, 10),
                new EndpointLimit(10, 10)));
        AtomicInteger passed = new AtomicInteger();

        assertThat(run(filter, postJson("/api/v1/auth/register", "10.0.0.9", "{broken"), passed).getStatus())
                .isEqualTo(200);
        assertThat(run(filter, postJson("/api/v1/auth/register", "10.0.0.9", "{broken"), passed).getStatus())
                .isEqualTo(429);
        assertThat(passed.get()).isEqualTo(1);
    }

    @Test
    void ignoresNonAuthEndpoints() throws Exception {
        AuthRateLimitFilter filter = newFilter(new AuthRateLimitProperties(
                true, 60, 100,
                new EndpointLimit(1, 1),
                new EndpointLimit(1, 1),
                new EndpointLimit(1, 1)));
        AtomicInteger passed = new AtomicInteger();

        for (int i = 0; i < 5; i++) {
            MockHttpServletRequest req = new MockHttpServletRequest("GET", "/api/v1/health");
            req.setServletPath("/api/v1/health");
            req.setRemoteAddr("10.0.0.1");
            assertThat(run(filter, req, passed).getStatus()).isEqualTo(200);
        }
        assertThat(passed.get()).isEqualTo(5);
    }

    private AuthRateLimitFilter newFilter(AuthRateLimitProperties properties) {
        return new AuthRateLimitFilter(new AuthRateLimiter(properties), objectMapper,
                (request, response, retryAfter) -> {
                    response.setStatus(429);
                    response.setHeader(HttpHeaders.RETRY_AFTER, String.valueOf(retryAfter));
                });
    }

    private static MockHttpServletRequest postJson(String path, String ip, String body) {
        MockHttpServletRequest request = new MockHttpServletRequest("POST", path);
        request.setServletPath(path);
        request.setRemoteAddr(ip);
        request.setContentType(MediaType.APPLICATION_JSON_VALUE);
        request.setContent(body.getBytes(StandardCharsets.UTF_8));
        return request;
    }

    private static MockHttpServletResponse run(AuthRateLimitFilter filter,
                                               MockHttpServletRequest request,
                                               AtomicInteger passed) throws Exception {
        MockHttpServletResponse response = new MockHttpServletResponse();
        filter.doFilter(request, response, (req, res) -> passed.incrementAndGet());
        return response;
    }
}
