package com.diagramio.config;

import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.diagramio.api.HealthController;
import com.diagramio.domain.DatabaseHealth;
import com.diagramio.domain.share.ShareService;
import com.diagramio.infrastructure.security.JwtTokenProvider;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

/** ADR-013: proxy của Vite giữ Origin của trang nhưng đổi Host, nên profile dev phải cho phép các cổng Vite. */
@WebMvcTest(HealthController.class)
@Import(SecurityConfig.class)
@ActiveProfiles("dev")
class DevCorsConfigTest {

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

    @ParameterizedTest
    @ValueSource(strings = {"http://localhost:5173", "http://127.0.0.1:5173", "http://127.0.0.1:4173"})
    void viteOriginsPassThroughTheDevProxy(String origin) throws Exception {
        // Request tới endpoint không tồn tại vẫn đi qua CorsFilter; chỉ cần không bị chặn 403.
        mockMvc.perform(post("/api/v1/auth/login").header("Host", "127.0.0.1:8080").header("Origin", origin))
                .andExpect(header().string("Access-Control-Allow-Origin", origin))
                .andExpect(status().is(org.hamcrest.Matchers.not(403)));
    }
}
