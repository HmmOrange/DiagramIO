package com.diagramio.infrastructure.security;

import io.github.bucket4j.Bandwidth;
import io.github.bucket4j.Bucket;
import io.github.bucket4j.ConsumptionProbe;
import java.time.Duration;
import java.util.Comparator;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Bộ giới hạn tần suất (Token Bucket bằng Bucket4j) trong ứng dụng cho các endpoint auth,
 * áp dụng song song theo IP và theo principal (email hoặc hash của refresh token).
 *
 * <p>Map bucket có giới hạn {@code maxBuckets} và tự dọn mục hết hạn để tránh rò rỉ bộ nhớ
 * khi bị flood bằng IP hoặc email ngẫu nhiên.
 */
public class AuthRateLimiter {

    public enum AuthEndpoint {
        LOGIN,
        REGISTER,
        REFRESH
    }

    public record RateLimitResult(boolean allowed, long retryAfterSeconds) {
        public static final RateLimitResult ALLOWED = new RateLimitResult(true, 0L);

        public static RateLimitResult rejected(long retryAfterSeconds) {
            return new RateLimitResult(false, Math.max(1L, retryAfterSeconds));
        }
    }

    private static final long NANOS_PER_SECOND = 1_000_000_000L;

    private final AuthRateLimitProperties properties;
    private final Duration window;
    private final long staleNanos;
    private final ConcurrentHashMap<String, BucketEntry> buckets = new ConcurrentHashMap<>();

    public AuthRateLimiter(AuthRateLimitProperties properties) {
        this.properties = properties != null ? properties : AuthRateLimitProperties.defaults();
        this.window = Duration.ofSeconds(this.properties.windowSeconds());
        this.staleNanos = this.window.toNanos() * 2L;
    }

    public boolean isEnabled() {
        return properties.enabled();
    }

    public RateLimitResult tryConsumeIp(AuthEndpoint endpoint, String clientIp) {
        if (!properties.enabled() || clientIp == null || clientIp.isBlank()) {
            return RateLimitResult.ALLOWED;
        }
        long capacity = limitFor(endpoint).ipLimit();
        return consume(endpoint.name() + ":ip:" + clientIp, capacity);
    }

    public RateLimitResult tryConsumePrincipal(AuthEndpoint endpoint, String principalKey) {
        if (!properties.enabled() || principalKey == null || principalKey.isBlank()) {
            return RateLimitResult.ALLOWED;
        }
        long capacity = limitFor(endpoint).principalLimit();
        return consume(endpoint.name() + ":principal:" + principalKey, capacity);
    }

    int bucketCount() {
        return buckets.size();
    }

    private RateLimitResult consume(String key, long capacity) {
        long nowNanos = System.nanoTime();
        BucketEntry entry = buckets.get(key);
        if (entry == null) {
            evictIfNeeded(nowNanos);
            entry = buckets.computeIfAbsent(key, ignored -> new BucketEntry(newBucket(capacity), nowNanos));
        }
        entry.lastAccessNanos.set(nowNanos);

        ConsumptionProbe probe = entry.bucket.tryConsumeAndReturnRemaining(1L);
        if (probe.isConsumed()) {
            return RateLimitResult.ALLOWED;
        }
        long waitSeconds = (probe.getNanosToWaitForRefill() + NANOS_PER_SECOND - 1L) / NANOS_PER_SECOND;
        return RateLimitResult.rejected(waitSeconds);
    }

    private Bucket newBucket(long capacity) {
        Bandwidth limit = Bandwidth.builder()
                .capacity(capacity)
                .refillGreedy(capacity, window)
                .build();
        return Bucket.builder().addLimit(limit).build();
    }

    private AuthRateLimitProperties.EndpointLimit limitFor(AuthEndpoint endpoint) {
        return switch (endpoint) {
            case LOGIN -> properties.login();
            case REGISTER -> properties.register();
            case REFRESH -> properties.refresh();
        };
    }

    private void evictIfNeeded(long nowNanos) {
        int maxBuckets = properties.maxBuckets();
        if (buckets.size() < maxBuckets) {
            return;
        }
        buckets.entrySet().removeIf(e -> nowNanos - e.getValue().lastAccessNanos.get() > staleNanos);
        if (buckets.size() < maxBuckets) {
            return;
        }
        int toRemove = Math.max(1, buckets.size() - maxBuckets + Math.max(1, maxBuckets / 10));
        buckets.entrySet().stream()
                .sorted(Comparator.comparingLong(e -> e.getValue().lastAccessNanos.get()))
                .limit(toRemove)
                .map(Map.Entry::getKey)
                .forEach(buckets::remove);
    }

    private static final class BucketEntry {
        final Bucket bucket;
        final AtomicLong lastAccessNanos;

        BucketEntry(Bucket bucket, long nowNanos) {
            this.bucket = bucket;
            this.lastAccessNanos = new AtomicLong(nowNanos);
        }
    }
}
