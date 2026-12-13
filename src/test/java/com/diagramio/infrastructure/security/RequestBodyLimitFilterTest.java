package com.diagramio.infrastructure.security;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.fail;

import jakarta.servlet.ServletInputStream;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.DelegatingServletInputStream;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

class RequestBodyLimitFilterTest {

    private final RequestBodyLimitFilter filter = new RequestBodyLimitFilter(4,
            (request, response) -> response.setStatus(413));
    private final MockHttpServletResponse response = new MockHttpServletResponse();

    @Test
    void rejectsLargeContentLengthWithoutReadingAnyBytes() throws Exception {
        var request = new MockHttpServletRequest() {
            @Override public long getContentLengthLong() { return 1L << 32; }
            @Override public ServletInputStream getInputStream() { return fail("unexpected body read"); }
        };
        filter.doFilter(request, response, (req, res) -> fail("unexpected dispatch"));
        assertThat(response.getStatus()).isEqualTo(413);
    }

    @Test
    void unknownLengthStopsAtFirstExcessByte() throws Exception {
        var source = new ByteArrayInputStream(new byte[100]);
        filter.doFilter(unknownLength(source), response, (req, res) -> fail("unexpected dispatch"));
        assertThat(response.getStatus()).isEqualTo(413);
        assertThat(source.available()).isEqualTo(95);
    }

    @Test
    void replaysExactlyFourUtf8BytesOnce() throws Exception {
        byte[] bytes = "aắ".getBytes(StandardCharsets.UTF_8);
        filter.doFilter(unknownLength(new ByteArrayInputStream(bytes)), response, (req, res) -> {
            assertThat(req.getInputStream().readAllBytes()).isEqualTo(bytes);
            assertThat(req.getInputStream().read()).isEqualTo(-1);
            res.getWriter().write("ok");
        });
        assertThat(response.getContentAsString()).isEqualTo("ok");
    }

    private MockHttpServletRequest unknownLength(ByteArrayInputStream source) {
        return new MockHttpServletRequest() {
            private final ServletInputStream input = new DelegatingServletInputStream(source);
            @Override public long getContentLengthLong() { return -1; }
            @Override public ServletInputStream getInputStream() { return input; }
        };
    }
}
