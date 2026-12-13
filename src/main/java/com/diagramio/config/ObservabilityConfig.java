package com.diagramio.config;

import org.springframework.boot.actuate.autoconfigure.security.servlet.EndpointRequest;
import org.springframework.boot.actuate.autoconfigure.web.server.ManagementPortType;
import org.springframework.boot.actuate.health.HealthEndpoint;
import org.springframework.boot.actuate.metrics.export.prometheus.PrometheusScrapeEndpoint;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.core.env.ConfigurableEnvironment;
import org.springframework.core.env.Environment;
import org.springframework.http.HttpStatus;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.AuthenticationEntryPoint;
import org.springframework.security.web.SecurityFilterChain;

/**
 * Actuator và Prometheus (ADR-015).
 *
 * <p>Endpoint actuator chạy ở management port riêng ({@code management.server.port}, mặc định 8081). Port này
 * không publish ra ngoài, chỉ Prometheus trong cùng mạng Docker gọi tới, nên không cần đăng nhập.
 *
 * <p>Spring Boot vẫn áp {@code springSecurityFilterChain} của app lên management port, và chuỗi chính trong
 * {@link SecurityConfig} chỉ đòi đăng nhập, mà ai cũng tự đăng ký được tài khoản. Vì vậy ở đây có một chuỗi
 * riêng, xếp trước, bắt mọi endpoint actuator đang mở và tự quyết định, không để rơi xuống chuỗi chính:
 * <ul>
 *   <li>management port tách riêng: chỉ {@code health} và {@code prometheus} được mở, không cần đăng nhập;</li>
 *   <li>endpoint actuator khác (khi lỡ cấu hình {@code exposure.include=*}): 403, kể cả đã đăng nhập;</li>
 *   <li>management port trùng port chính: chặn hết actuator (403), vì khi đó nó nằm trên port công khai.</li>
 * </ul>
 * Khi port tách riêng, {@code /actuator/**} ở port chính không có endpoint nào và đi qua chuỗi chính (401/404).
 * Chuỗi này không gắn filter JWT, X-Share-Token hay rate limit. Từ chối bằng {@code setStatus} thay vì
 * {@code sendError}, để request không bị chuyển sang {@code /error} rồi đi qua chuỗi chính lần nữa.
 */
@Configuration
public class ObservabilityConfig {

    @Bean
    @Order(1)
    SecurityFilterChain actuatorSecurityFilterChain(HttpSecurity http, Environment environment) throws Exception {
        boolean separatePort = ManagementPortType.get(environment) == ManagementPortType.DIFFERENT;
        AuthenticationEntryPoint forbidden = (request, response, e) -> response.setStatus(HttpStatus.FORBIDDEN.value());
        http
                .securityMatcher(EndpointRequest.toAnyEndpoint())
                .csrf(AbstractHttpConfigurer::disable)
                .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .exceptionHandling(e -> e
                        .authenticationEntryPoint(forbidden)
                        .accessDeniedHandler((request, response, ex) -> forbidden.commence(request, response, null)))
                .authorizeHttpRequests(auth -> {
                    if (separatePort) {
                        auth.requestMatchers(EndpointRequest.to(HealthEndpoint.class, PrometheusScrapeEndpoint.class))
                                .permitAll();
                    }
                    auth.anyRequest().denyAll();
                });
        return http.build();
    }

    @Bean
    FeatureFlagsMetrics featureFlagsMetrics(ConfigurableEnvironment environment) {
        return new FeatureFlagsMetrics(environment);
    }
}
