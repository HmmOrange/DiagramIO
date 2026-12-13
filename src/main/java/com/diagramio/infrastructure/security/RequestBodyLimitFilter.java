package com.diagramio.infrastructure.security;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import org.springframework.web.filter.OncePerRequestFilter;

/** Chặn trước khi bộ giới hạn đăng nhập hoặc Spring MVC đọc JSON. */
public final class RequestBodyLimitFilter extends OncePerRequestFilter {

    @FunctionalInterface
    public interface RejectedHandler {
        void reject(HttpServletRequest request, HttpServletResponse response) throws IOException;
    }

    private final int maxBytes;
    private final RejectedHandler handler;

    public RequestBodyLimitFilter(int maxBytes, RejectedHandler handler) {
        this.maxBytes = maxBytes;
        this.handler = handler;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws IOException, ServletException {
        long length = request.getContentLengthLong();
        if (length > maxBytes) {
            handler.reject(request, response);
            return;
        }
        // Tomcat giới hạn luồng theo Content-Length. Không sao chép body khi đã biết độ dài.
        if (length >= 0 || request.getInputStream().isFinished()) {
            chain.doFilter(request, response);
            return;
        }

        // Không dựa vào header Transfer-Encoding vì HTTP/2 cũng có thể thiếu Content-Length.
        CachedPrefixRequest bounded = CachedPrefixRequest.peek(request, maxBytes);
        if (bounded.truncated()) {
            handler.reject(request, response);
            return;
        }
        chain.doFilter(bounded, response);
    }
}
