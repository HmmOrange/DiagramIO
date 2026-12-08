package com.diagramio.domain.exception;

/**
 * Ngoại lệ miền khi tài nguyên xử lý tạm thời quá tải (ví dụ bulkhead BCrypt hết slot).
 * Tầng API map sang 503 Service Unavailable kèm header Retry-After.
 */
public class ServiceBusyException extends DomainException {

    private final long retryAfterSeconds;

    public ServiceBusyException(String message, long retryAfterSeconds) {
        super(message);
        this.retryAfterSeconds = Math.max(1L, retryAfterSeconds);
    }

    public long retryAfterSeconds() {
        return retryAfterSeconds;
    }
}
