package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.diagram.Diagram;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.time.Duration;
import java.util.Optional;
import java.util.UUID;

/**
 * Giữ sơ đồ trong bộ nhớ của chính instance này (Caffeine), theo khóa (id, version) (ADR-006).
 *
 * <p>Dung lượng tính bằng byte ước lượng ({@code maximumWeight}); entry không được đọc trong
 * {@code expireAfterAccess} thì bị bỏ. {@link Diagram} có setter và service sửa thẳng object nhận được, nên cache
 * giữ bản riêng và mỗi lần đọc trả một bản sao; {@code DiagramData} bất biến nên chép nông là đủ.
 */
public class CaffeineDiagramCacheStore implements DiagramCacheStore {

    /** Phần cố định ước lượng cho mỗi entry (object Diagram, khóa, node của cache), ngoài chuỗi JSON. */
    private static final int ENTRY_OVERHEAD_BYTES = 512;

    private final Cache<Key, Diagram> cache;

    public CaffeineDiagramCacheStore(long maxBytes, Duration expireAfterAccess) {
        this.cache = Caffeine.newBuilder()
                .maximumWeight(maxBytes)
                .weigher((Key key, Diagram diagram) -> weightOf(diagram))
                .expireAfterAccess(expireAfterAccess)
                .recordStats()
                .build();
    }

    @Override
    public Optional<Diagram> get(UUID id, int version) {
        return Optional.ofNullable(cache.getIfPresent(new Key(id, version))).map(CaffeineDiagramCacheStore::copyOf);
    }

    @Override
    public void put(Diagram diagram) {
        if (diagram.getId() != null && diagram.getVersion() != null) {
            cache.put(new Key(diagram.getId(), diagram.getVersion()), copyOf(diagram));
        }
    }

    @Override
    public void evict(UUID id, int version) {
        cache.invalidate(new Key(id, version));
    }

    /** Cache bên dưới, để gắn metric (hit, miss, eviction, dung lượng) và để test. */
    public Cache<?, ?> cache() {
        return cache;
    }

    private static int weightOf(Diagram diagram) {
        long json = diagram.getData() == null ? 0 : heapBytesOf(diagram.getData().json());
        long title = heapBytesOf(diagram.getTitle());
        return (int) Math.min(Integer.MAX_VALUE, ENTRY_OVERHEAD_BYTES + json + title);
    }

    /**
     * Ước lượng dung lượng mảng ký tự trên JVM (Compact Strings): 1 byte/ký tự khi thuần Latin-1 (phổ biến với JSON
     * ASCII), 2 byte/ký tự khi có ký tự ngoài Latin-1. Chỉ chạy lúc nạp entry, không chạy lúc cache hit.
     */
    private static long heapBytesOf(String value) {
        if (value == null) {
            return 0;
        }
        int len = value.length();
        for (int i = 0; i < len; i++) {
            if (value.charAt(i) > 0xFF) {
                return 2L * len;
            }
        }
        return len;
    }

    static Diagram copyOf(Diagram d) {
        return new Diagram(d.getId(), d.getTitle(), d.getDiagramType(), d.getData(), d.getVersion(), d.isPublic(),
                d.getOwnerId(), d.getUpdatedBy(), d.getCreatedAt(), d.getUpdatedAt());
    }

    private record Key(UUID id, int version) {
    }
}
