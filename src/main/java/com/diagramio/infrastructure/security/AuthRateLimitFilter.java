package com.diagramio.infrastructure.security;

import com.diagramio.infrastructure.security.AuthRateLimiter.AuthEndpoint;
import com.diagramio.infrastructure.security.AuthRateLimiter.RateLimitResult;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ReadListener;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletInputStream;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.SequenceInputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.Locale;
import org.springframework.http.HttpMethod;
import org.springframework.web.filter.OncePerRequestFilter;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * Filter rate limit cho {@code POST /api/v1/auth/login}, {@code /register}, {@code /refresh-token}.
 *
 * <p>Kiểm tra theo IP trước; nếu qua, đọc tối đa 16 KB phần đầu của body để trích principal
 * ({@code email} chuẩn hóa hoặc SHA-256 của {@code refreshToken}) rồi phát lại nguyên vẹn stream
 * cho controller phía sau. Không đánh dấu {@code @Component}, được gắn trong {@code SecurityConfig}.
 */
public class AuthRateLimitFilter extends OncePerRequestFilter {

    @FunctionalInterface
    public interface RejectedHandler {
        void onRejected(HttpServletRequest request, HttpServletResponse response, long retryAfterSeconds)
                throws IOException;
    }

    private static final int MAX_INSPECT_BYTES = 16 * 1024;

    private final AuthRateLimiter rateLimiter;
    private final ObjectMapper objectMapper;
    private final RejectedHandler rejectedHandler;

    public AuthRateLimitFilter(AuthRateLimiter rateLimiter,
                               ObjectMapper objectMapper,
                               RejectedHandler rejectedHandler) {
        this.rateLimiter = rateLimiter;
        this.objectMapper = objectMapper;
        this.rejectedHandler = rejectedHandler;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        AuthEndpoint endpoint = matchEndpoint(request);
        if (endpoint == null || !rateLimiter.isEnabled()) {
            chain.doFilter(request, response);
            return;
        }

        RateLimitResult ipResult = rateLimiter.tryConsumeIp(endpoint, request.getRemoteAddr());
        if (!ipResult.allowed()) {
            rejectedHandler.onRejected(request, response, ipResult.retryAfterSeconds());
            return;
        }

        CachedPrefixRequest wrapped = CachedPrefixRequest.peek(request, MAX_INSPECT_BYTES);
        String principalKey = extractPrincipalKey(endpoint, wrapped.prefixBytes(), wrapped.truncated());
        if (principalKey != null) {
            RateLimitResult principalResult = rateLimiter.tryConsumePrincipal(endpoint, principalKey);
            if (!principalResult.allowed()) {
                rejectedHandler.onRejected(request, response, principalResult.retryAfterSeconds());
                return;
            }
        }

        chain.doFilter(wrapped, response);
    }

    private AuthEndpoint matchEndpoint(HttpServletRequest request) {
        if (!HttpMethod.POST.matches(request.getMethod())) {
            return null;
        }
        String path = request.getServletPath();
        if (path == null || path.isEmpty()) {
            path = request.getRequestURI();
        }
        if ("/api/v1/auth/login".equals(path)) {
            return AuthEndpoint.LOGIN;
        }
        if ("/api/v1/auth/register".equals(path)) {
            return AuthEndpoint.REGISTER;
        }
        if ("/api/v1/auth/refresh-token".equals(path)) {
            return AuthEndpoint.REFRESH;
        }
        return null;
    }

    private String extractPrincipalKey(AuthEndpoint endpoint, byte[] bodyBytes, boolean truncated) {
        if (truncated || bodyBytes.length == 0) {
            return null;
        }
        try {
            JsonNode root = objectMapper.readTree(bodyBytes);
            if (root == null || !root.isObject()) {
                return null;
            }
            return switch (endpoint) {
                case LOGIN, REGISTER -> {
                    JsonNode emailNode = root.get("email");
                    if (emailNode == null || !emailNode.isString()) {
                        yield null;
                    }
                    String normalized = emailNode.asString().trim().toLowerCase(Locale.ROOT);
                    yield normalized.isEmpty() ? null : normalized;
                }
                case REFRESH -> {
                    JsonNode tokenNode = root.get("refreshToken");
                    if (tokenNode == null || !tokenNode.isString()) {
                        yield null;
                    }
                    String trimmed = tokenNode.asString().trim();
                    yield trimmed.isEmpty() ? null : sha256(trimmed);
                }
            };
        } catch (JacksonException ignored) {
            // Body JSON hỏng: vẫn đã kiểm giới hạn theo IP ở trên, để Spring MVC trả 400 bình thường.
            return null;
        }
    }

    private static String sha256(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is not available", ex);
        }
    }

    /**
     * Đọc trước tối đa {@code maxBytes} byte để kiểm principal mà không nạp toàn bộ body lớn vào RAM,
     * sau đó ghép lại stream gốc để controller đọc như bình thường.
     */
    private static final class CachedPrefixRequest extends HttpServletRequestWrapper {

        private final byte[] prefix;
        private final boolean truncated;
        private final InputStream remaining;
        private ServletInputStream inputStream;
        private BufferedReader reader;

        private CachedPrefixRequest(HttpServletRequest request, byte[] prefix, boolean truncated,
                                    InputStream remaining) {
            super(request);
            this.prefix = prefix;
            this.truncated = truncated;
            this.remaining = remaining;
        }

        static CachedPrefixRequest peek(HttpServletRequest request, int maxBytes) throws IOException {
            InputStream raw = request.getInputStream();
            ByteArrayOutputStream buffer = new ByteArrayOutputStream();
            byte[] chunk = new byte[Math.min(1024, maxBytes)];
            int total = 0;
            boolean truncated = false;
            while (total <= maxBytes) {
                int toRead = Math.min(chunk.length, maxBytes + 1 - total);
                int read = raw.read(chunk, 0, toRead);
                if (read == -1) {
                    break;
                }
                buffer.write(chunk, 0, read);
                total += read;
                if (total > maxBytes) {
                    truncated = true;
                    break;
                }
            }
            return new CachedPrefixRequest(request, buffer.toByteArray(), truncated, raw);
        }

        byte[] prefixBytes() {
            return prefix;
        }

        boolean truncated() {
            return truncated;
        }

        @Override
        public ServletInputStream getInputStream() {
            if (inputStream == null) {
                InputStream combined = truncated
                        ? new SequenceInputStream(new ByteArrayInputStream(prefix), remaining)
                        : new ByteArrayInputStream(prefix);
                inputStream = new DelegatingServletInputStream(combined);
            }
            return inputStream;
        }

        @Override
        public BufferedReader getReader() throws IOException {
            if (reader == null) {
                String encoding = getCharacterEncoding();
                reader = new BufferedReader(new InputStreamReader(getInputStream(),
                        encoding != null ? encoding : StandardCharsets.UTF_8.name()));
            }
            return reader;
        }
    }

    private static final class DelegatingServletInputStream extends ServletInputStream {

        private final InputStream delegate;
        private boolean finished;

        DelegatingServletInputStream(InputStream delegate) {
            this.delegate = delegate;
        }

        @Override
        public int read() throws IOException {
            int value = delegate.read();
            if (value == -1) {
                finished = true;
            }
            return value;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            int read = delegate.read(b, off, len);
            if (read == -1) {
                finished = true;
            }
            return read;
        }

        @Override
        public boolean isFinished() {
            return finished;
        }

        @Override
        public boolean isReady() {
            return true;
        }

        @Override
        public void setReadListener(ReadListener readListener) {
            throw new UnsupportedOperationException("Async read listener is not supported");
        }
    }
}
