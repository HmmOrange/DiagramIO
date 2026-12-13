package com.diagramio.config;

import com.diagramio.api.CallerArgumentResolver;
import com.diagramio.api.dto.ErrorResponse;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.infrastructure.security.RequestBodyLimitFilter;
import com.fasterxml.jackson.core.StreamReadConstraints;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Instant;
import java.util.List;
import org.springframework.boot.autoconfigure.jackson.Jackson2ObjectMapperBuilderCustomizer;
import org.springframework.boot.web.embedded.tomcat.TomcatConnectorCustomizer;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.Ordered;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.method.support.HandlerMethodArgumentResolver;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/** Giới hạn đầu vào HTTP và đăng ký bộ phân giải người gọi. */
@Configuration
public class WebConfig implements WebMvcConfigurer {

    // Chừa chỗ cho title, version và các trường bao ngoài data. Đồng bộ với gateway/limits.conf.
    static final int MAX_BODY_BYTES = DiagramData.MAX_BYTES + 64 * 1024;

    @Bean
    TomcatConnectorCustomizer deferContinueUntilRead() {
        // Với Expect: 100-continue, có thể trả 413 ngay từ header mà client chưa gửi body.
        return connector -> connector.setProperty("continueResponseTiming", "onRead");
    }

    @Bean
    FilterRegistrationBean<RequestBodyLimitFilter> requestBodyLimit(ObjectMapper mapper) {
        var filter = new RequestBodyLimitFilter(MAX_BODY_BYTES, (request, response) -> {
            HttpStatus status = HttpStatus.PAYLOAD_TOO_LARGE;
            response.setStatus(status.value());
            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
            mapper.writeValue(response.getOutputStream(), new ErrorResponse(Instant.now(), status.value(),
                    status.getReasonPhrase(), "Request body exceeds " + MAX_BODY_BYTES + " bytes",
                    request.getRequestURI()));
        });
        var registration = new FilterRegistrationBean<>(filter);
        registration.addUrlPatterns("/api/v1/*");
        registration.setOrder(Ordered.HIGHEST_PRECEDENCE + 1);
        return registration;
    }

    @Bean
    Jackson2ObjectMapperBuilderCustomizer requestJsonLimits() {
        var constraints = StreamReadConstraints.builder()
                .maxDocumentLength(MAX_BODY_BYTES)
                .maxNestingDepth(128)
                .build();
        return builder -> builder.postConfigurer(mapper -> mapper.getFactory().setStreamReadConstraints(constraints));
    }

    @Override
    public void addArgumentResolvers(List<HandlerMethodArgumentResolver> resolvers) {
        resolvers.add(new CallerArgumentResolver());
    }
}
