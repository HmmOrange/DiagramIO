package com.diagramio.infrastructure.security;

import com.diagramio.domain.auth.PasswordHasher;
import com.diagramio.domain.exception.InvalidInputException;
import com.diagramio.domain.exception.ServiceBusyException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Component;

/**
 * Cài đặt {@link PasswordHasher} bằng BCrypt (strength mặc định 10, khớp hash tài khoản mẫu ở V2),
 * bọc bằng Bulkhead {@link Semaphore} để giới hạn số phép băm chạy đồng thời theo số CPU core.
 *
 * <p>Khi hết slot sau thời gian chờ ngắn, ném {@link ServiceBusyException} để tầng API trả
 * 503 + {@code Retry-After} thay vì để luồng login/register chiếm cạn CPU của các endpoint khác.
 */
@Component
public class BCryptPasswordHasher implements PasswordHasher {

    private static final String OVERLOADED_MESSAGE = "Authentication service is temporarily overloaded, please retry";

    private final BCryptPasswordEncoder encoder = new BCryptPasswordEncoder();
    private final Semaphore semaphore;
    private final Duration acquireTimeout;
    private final long retryAfterSeconds;

    @Autowired
    public BCryptPasswordHasher(PasswordHasherProperties properties) {
        this(properties.resolvedMaxConcurrency(),
                Duration.ofMillis(properties.resolvedAcquireTimeoutMs()),
                properties.resolvedRetryAfterSeconds());
    }

    public BCryptPasswordHasher() {
        this(Math.max(1, Runtime.getRuntime().availableProcessors()), Duration.ofMillis(200), 1L);
    }

    public BCryptPasswordHasher(int maxConcurrency, Duration acquireTimeout, long retryAfterSeconds) {
        this(new Semaphore(Math.max(1, maxConcurrency), true), acquireTimeout, retryAfterSeconds);
    }

    BCryptPasswordHasher(Semaphore semaphore, Duration acquireTimeout, long retryAfterSeconds) {
        this.semaphore = semaphore;
        this.acquireTimeout = acquireTimeout.isNegative() ? Duration.ZERO : acquireTimeout;
        this.retryAfterSeconds = Math.max(1L, retryAfterSeconds);
    }

    @Override
    public String hash(String rawPassword) {
        return executeWithBulkhead(() -> {
            if (rawPassword == null) {
                throw new IllegalArgumentException("Password is required");
            }
            // BCrypt giới hạn theo byte, còn @Size trên DTO đếm ký tự.
            if (rawPassword.getBytes(StandardCharsets.UTF_8).length > 72) {
                throw new InvalidInputException("Password must not exceed 72 UTF-8 bytes");
            }
            return encoder.encode(rawPassword);
        });
    }

    @Override
    public boolean matches(String rawPassword, String passwordHash) {
        return executeWithBulkhead(() -> encoder.matches(rawPassword, passwordHash));
    }

    private <T> T executeWithBulkhead(Supplier<T> action) {
        boolean acquired = false;
        try {
            acquired = semaphore.tryAcquire(acquireTimeout.toMillis(), TimeUnit.MILLISECONDS);
            if (!acquired) {
                throw new ServiceBusyException(OVERLOADED_MESSAGE, retryAfterSeconds);
            }
            return action.get();
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new ServiceBusyException(OVERLOADED_MESSAGE, retryAfterSeconds);
        } finally {
            if (acquired) {
                semaphore.release();
            }
        }
    }
}
