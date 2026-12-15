package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.diagram.Diagram;
import io.lettuce.core.ClientOptions;
import io.lettuce.core.RedisClient;
import io.lettuce.core.RedisURI;
import io.lettuce.core.SetArgs;
import io.lettuce.core.SocketOptions;
import io.lettuce.core.TimeoutOptions;
import io.lettuce.core.api.StatefulRedisConnection;
import io.lettuce.core.codec.ByteArrayCodec;
import io.lettuce.core.codec.RedisCodec;
import io.lettuce.core.codec.StringCodec;
import java.time.Duration;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.atomic.LongAdder;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Lưu sơ đồ ở Redis, dùng chung cho mọi instance (ADR-006). Khóa {@code diagram:{id}:v{version}}, giá trị là
 * {@link DiagramBinaryCodec}, hết hạn sau {@code ttl}; Redis tự đẩy entry ra theo {@code maxmemory-policy}.
 *
 * <p><b>Lỗi thì đọc CSDL (fail-open).</b> Lệnh có timeout; khi mất kết nối Lettuce từ chối lệnh ngay thay vì xếp
 * hàng. Sau một lỗi, bỏ qua Redis trong {@link #BYPASS_AFTER_ERROR} để request không phải chờ timeout liên tục
 * khi Redis chết; hết khoảng đó thì thử lại.
 *
 * <p>Kết nối mở lần đầu khi cần (app vẫn khởi động khi Redis chưa sẵn sàng). Một kết nối Lettuce dùng chung cho
 * mọi luồng là đúng cách dùng của Lettuce (multiplex), không cần pool.
 */
public class RedisDiagramCacheStore implements DiagramCacheStore, AutoCloseable {

    static final Duration BYPASS_AFTER_ERROR = Duration.ofSeconds(5);

    private static final Logger log = LoggerFactory.getLogger(RedisDiagramCacheStore.class);
    private static final RedisCodec<String, byte[]> CODEC = RedisCodec.of(StringCodec.UTF8, ByteArrayCodec.INSTANCE);

    private final RedisClient client;
    private final SetArgs setArgs;
    private final Object connectLock = new Object();
    private volatile StatefulRedisConnection<String, byte[]> connection;
    /** {@code System.nanoTime()} tới lúc được thử Redis lại; 0 khi không bỏ qua. */
    private volatile long bypassUntil;

    private final LongAdder hits = new LongAdder();
    private final LongAdder misses = new LongAdder();
    private final LongAdder errors = new LongAdder();
    private final LongAdder bypassed = new LongAdder();

    public RedisDiagramCacheStore(String url, Duration timeout, Duration ttl) {
        RedisURI uri = RedisURI.create(Objects.requireNonNull(url, "url"));
        uri.setTimeout(timeout);
        this.client = RedisClient.create(uri);
        this.client.setOptions(ClientOptions.builder()
                .autoReconnect(true)
                .disconnectedBehavior(ClientOptions.DisconnectedBehavior.REJECT_COMMANDS)
                .socketOptions(SocketOptions.builder().connectTimeout(timeout).build())
                .timeoutOptions(TimeoutOptions.enabled(timeout))
                .build());
        this.setArgs = SetArgs.Builder.px(ttl.toMillis());
    }

    @Override
    public Optional<Diagram> get(UUID id, int version) {
        byte[] bytes;
        try {
            StatefulRedisConnection<String, byte[]> redis = connection();
            if (redis == null) {
                bypassed.increment();
                return Optional.empty();
            }
            bytes = redis.sync().get(key(id, version));
        } catch (RuntimeException e) {
            failed(e);
            return Optional.empty();
        }
        Diagram diagram = bytes == null ? null : decode(bytes);
        if (diagram == null || !id.equals(diagram.getId()) || !Integer.valueOf(version).equals(diagram.getVersion())) {
            misses.increment();
            return Optional.empty();
        }
        hits.increment();
        return Optional.of(diagram);
    }

    @Override
    public void put(Diagram diagram) {
        if (diagram.getId() == null || diagram.getVersion() == null) {
            return;
        }
        try {
            StatefulRedisConnection<String, byte[]> redis = connection();
            if (redis != null) {
                redis.async().set(key(diagram.getId(), diagram.getVersion()), DiagramBinaryCodec.encode(diagram),
                        setArgs).whenComplete((ok, error) -> {
                            if (error != null) {
                                failed(error);
                            }
                        });
            }
        } catch (RuntimeException e) {
            failed(e);
        }
    }

    @Override
    public void evict(UUID id, int version) {
        try {
            StatefulRedisConnection<String, byte[]> redis = connection();
            if (redis != null) {
                redis.async().unlink(key(id, version)).whenComplete((n, error) -> {
                    if (error != null) {
                        failed(error);
                    }
                });
            }
        } catch (RuntimeException e) {
            failed(e);
        }
    }

    /** Lượt đọc tìm thấy entry. */
    public long hits() {
        return hits.sum();
    }

    /** Lượt đọc không có entry (phải đọc CSDL). */
    public long misses() {
        return misses.sum();
    }

    /** Lệnh Redis lỗi (timeout, mất kết nối, dữ liệu hỏng). */
    public long errors() {
        return errors.sum();
    }

    /** Lượt đọc bỏ qua Redis vì vừa có lỗi. */
    public long bypassed() {
        return bypassed.sum();
    }

    @Override
    public void close() {
        StatefulRedisConnection<String, byte[]> redis = connection;
        if (redis != null) {
            redis.close();
        }
        client.shutdown();
    }

    static String key(UUID id, int version) {
        return "diagram:" + id + ":v" + version;
    }

    /**
     * Kết nối tới Redis, mở lần đầu khi cần; {@code null} khi đang bỏ qua Redis sau lỗi. Mở kết nối thất bại thì
     * ném lỗi để nơi gọi ghi nhận.
     */
    private StatefulRedisConnection<String, byte[]> connection() {
        if (bypassing()) {
            return null;
        }
        StatefulRedisConnection<String, byte[]> redis = connection;
        if (redis != null) {
            return redis;
        }
        synchronized (connectLock) {
            if (connection == null) {
                // Luồng khác vừa thử kết nối và lỗi trong lúc luồng này chờ khóa: không thử lại ngay
                if (bypassing()) {
                    return null;
                }
                connection = client.connect(CODEC);
            }
            return connection;
        }
    }

    /** Entry hỏng hay sai định dạng chỉ là miss của riêng khóa đó, không phải Redis lỗi: không bỏ qua Redis. */
    private Diagram decode(byte[] bytes) {
        try {
            return DiagramBinaryCodec.decode(bytes);
        } catch (RuntimeException e) {
            errors.increment();
            log.debug("Bỏ qua entry Redis không đọc được: {}", e.toString());
            return null;
        }
    }

    private boolean bypassing() {
        long until = bypassUntil;
        return until != 0 && System.nanoTime() - until < 0;
    }

    private void failed(Throwable error) {
        errors.increment();
        boolean alreadyBypassing = bypassing();
        bypassUntil = System.nanoTime() + BYPASS_AFTER_ERROR.toNanos();
        if (!alreadyBypassing) {
            log.warn("Redis cache lỗi, đọc thẳng CSDL trong {} s: {}", BYPASS_AFTER_ERROR.toSeconds(), error.toString());
        }
    }
}
