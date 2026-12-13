package com.diagramio.config;

import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.options;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.diagramio.api.HealthController;
import com.diagramio.domain.DatabaseHealth;
import com.diagramio.domain.share.ShareService;
import com.diagramio.infrastructure.security.JwtTokenProvider;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

/** ADR-013 không cần DB: allowlist, preflight trước xác thực, origin lạ bị chặn, cùng origin không bị coi là CORS. */
@WebMvcTest(HealthController.class)
@Import(SecurityConfig.class)
@TestPropertySource(properties = "app.cors.allowed-origins=http://allowed.test")
class CorsConfigTest {

    @Autowired
    private MockMvc mockMvc;

    @MockitoBean
    private JwtTokenProvider jwtTokenProvider;

    @MockitoBean
    private ShareService shareService;

    @MockitoBean
    private DatabaseHealth databaseHealth;

    @BeforeEach
    void databaseIsUp() {
        when(databaseHealth.isUp()).thenReturn(true);
    }

    @Test
    void preflightFromAllowedOriginSkipsAuthentication() throws Exception {
        mockMvc.perform(options("/api/v1/diagrams")
                        .header("Origin", "http://allowed.test")
                        .header("Access-Control-Request-Method", "POST")
                        .header("Access-Control-Request-Headers", "authorization,content-type,x-share-token"))
                .andExpect(status().isOk())
                .andExpect(header().string("Access-Control-Allow-Origin", "http://allowed.test"))
                .andExpect(header().doesNotExist("Access-Control-Allow-Credentials"));
    }

    @Test
    void preflightFromForeignOriginIs403() throws Exception {
        mockMvc.perform(options("/api/v1/diagrams")
                        .header("Origin", "http://evil.test")
                        .header("Access-Control-Request-Method", "POST"))
                .andExpect(status().isForbidden())
                .andExpect(header().doesNotExist("Access-Control-Allow-Origin"));
    }

    @Test
    void preflightWithUnlistedHeaderIs403() throws Exception {
        mockMvc.perform(options("/api/v1/diagrams")
                        .header("Origin", "http://allowed.test")
                        .header("Access-Control-Request-Method", "POST")
                        .header("Access-Control-Request-Headers", "x-custom"))
                .andExpect(status().isForbidden());
    }

    @Test
    void actualRequestFromForeignOriginIs403() throws Exception {
        mockMvc.perform(get("/api/v1/health").header("Origin", "http://evil.test"))
                .andExpect(status().isForbidden());
    }

    @Test
    void actualRequestFromAllowedOriginGetsHeader() throws Exception {
        mockMvc.perform(get("/api/v1/health").header("Origin", "http://allowed.test"))
                .andExpect(status().isOk())
                .andExpect(header().string("Access-Control-Allow-Origin", "http://allowed.test"));
    }

    @Test
    void sameOriginIsNotCors() throws Exception {
        mockMvc.perform(get("/api/v1/health").header("Origin", "http://localhost"))
                .andExpect(status().isOk())
                .andExpect(header().doesNotExist("Access-Control-Allow-Origin"));
    }

    @Test
    void wildcardOriginIsRefusedAtStartup() {
        assertThatThrownBy(() -> new SecurityConfig().corsConfigurationSource(List.of("*")))
                .isInstanceOf(IllegalStateException.class);
    }
}
