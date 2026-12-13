package com.diagramio.infrastructure.security;

import jakarta.servlet.ReadListener;
import jakarta.servlet.ServletInputStream;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.SequenceInputStream;
import java.nio.charset.StandardCharsets;
import org.springframework.util.FastByteArrayOutputStream;

/** Đọc nhiều nhất maxBytes + 1 byte rồi phát lại đúng một lần cho filter hoặc MVC phía sau. */
final class CachedPrefixRequest extends HttpServletRequestWrapper {

    private final FastByteArrayOutputStream prefix;
    private final boolean truncated;
    private final InputStream remaining;
    private ServletInputStream inputStream;
    private BufferedReader reader;

    private CachedPrefixRequest(HttpServletRequest request, FastByteArrayOutputStream prefix, boolean truncated,
                                InputStream remaining) {
        super(request);
        this.prefix = prefix;
        this.truncated = truncated;
        this.remaining = remaining;
    }

    static CachedPrefixRequest peek(HttpServletRequest request, int maxBytes) throws IOException {
        InputStream raw = request.getInputStream();
        FastByteArrayOutputStream buffer = new FastByteArrayOutputStream();
        byte[] chunk = new byte[Math.min(8192, maxBytes)];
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
        return new CachedPrefixRequest(request, buffer, truncated, raw);
    }

    byte[] prefixBytes() {
        return prefix.toByteArray();
    }

    boolean truncated() {
        return truncated;
    }

    @Override
    public ServletInputStream getInputStream() {
        if (inputStream == null) {
            InputStream combined = truncated
                    ? new SequenceInputStream(prefix.getInputStream(), remaining)
                    : prefix.getInputStream();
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
