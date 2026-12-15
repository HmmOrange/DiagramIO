package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.DiagramAccessInfo;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramSummary;
import com.diagramio.domain.diagram.DiagramType;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.time.Duration;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/**
 * Cache sơ đồ (kèm data) trong bộ nhớ của từng instance, bọc ngoài {@link DiagramRepository} thật (ADR-006).
 * Domain không biết có cache: {@code config} chỉ bọc khi bật {@code app.features.cache.mode=caffeine}.
 *
 * <p><b>Khóa là (id, version), không phải id.</b> Mỗi lần đọc vẫn hỏi CSDL một truy vấn nhẹ
 * {@link DiagramRepository#findAccessInfo} (id, owner, công khai, version; không đọc data), rồi mới lấy nội dung
 * theo đúng version đó. Một version chỉ ứng với một trạng thái đã commit, nên entry không bao giờ cũ và không cần
 * xóa cache giữa các instance:
 * <ul>
 *   <li>instance khác vừa sửa: version mới, khóa mới, cache miss, đọc lại;</li>
 *   <li>sơ đồ bị chuyển sang riêng tư: version cũng tăng nên quyền được kiểm trên trạng thái mới;</li>
 *   <li>sơ đồ đã xóa: truy vấn nhẹ không thấy dòng nào, trả rỗng (404) dù cache còn entry cũ.</li>
 * </ul>
 * Điều kiện: mọi thay đổi dòng {@code diagrams} phải tăng {@code version} (JPA {@code @Version} làm việc này;
 * câu SQL native nào ghi bảng này cũng phải tự {@code version = version + 1}).
 *
 * <p>Entry cũ không bị đọc nữa và tự rời cache theo dung lượng ({@code maximumWeight} tính bằng byte) hoặc
 * {@code expireAfterAccess}. Khi chính instance này lưu sơ đồ thì bỏ ngay entry của version cũ cho đỡ tốn bộ nhớ.
 *
 * <p>Không ghi vào cache khi đang trong transaction: transaction đó có thể đã sửa dòng mà chưa commit rồi
 * rollback, khi đó (id, version) sẽ gắn với nội dung không bao giờ tồn tại. Vẫn đọc từ cache được, vì khóa luôn
 * lấy từ version mà transaction đang thấy.
 *
 * <p>{@link Diagram} có setter và service sửa thẳng object nhận được (cập nhật, khôi phục), nên cache giữ bản
 * riêng và mỗi lần đọc trả một bản sao. {@code DiagramData} bất biến nên chép nông là đủ.
 */
public class CachingDiagramRepository implements DiagramRepository {

    /** Phần cố định ước lượng cho mỗi entry (object Diagram, khóa, node của cache), ngoài chuỗi JSON. */
    private static final int ENTRY_OVERHEAD_BYTES = 512;

    private final DiagramRepository delegate;
    private final Cache<Key, Diagram> cache;
    /** Single-flight ngoài Caffeine để không giữ bin-lock/chặn evictionLock trong lúc chờ truy vấn CSDL. */
    private final ConcurrentHashMap<Key, CompletableFuture<Optional<Diagram>>> inFlight = new ConcurrentHashMap<>();

    public CachingDiagramRepository(DiagramRepository delegate, long maxBytes, Duration expireAfterAccess) {
        this.delegate = Objects.requireNonNull(delegate, "delegate");
        this.cache = Caffeine.newBuilder()
                .maximumWeight(maxBytes)
                .weigher((Key key, Diagram diagram) -> weightOf(diagram))
                .expireAfterAccess(expireAfterAccess)
                .recordStats()
                .build();
    }

    @Override
    public boolean supportsVersionedLookup() {
        return true;
    }

    @Override
    public Optional<Diagram> findById(UUID id) {
        Optional<DiagramAccessInfo> current = delegate.findAccessInfo(id);
        if (current.isEmpty()) {
            return Optional.empty();
        }
        Integer version = current.get().version();
        if (version == null) {
            return delegate.findById(id);
        }
        return findById(id, version);
    }

    @Override
    public Optional<Diagram> findById(UUID id, int expectedVersion) {
        Key key = new Key(id, expectedVersion);
        Diagram cached = cache.getIfPresent(key);
        if (cached != null) {
            return Optional.of(copyOf(cached));
        }
        if (inTransaction()) {
            // Không ghi cache và không chia sẻ inFlight trong transaction: giao dịch có thể rollback.
            return delegate.findById(id);
        }
        CompletableFuture<Optional<Diagram>> created = new CompletableFuture<>();
        CompletableFuture<Optional<Diagram>> existing = inFlight.putIfAbsent(key, created);
        if (existing != null) {
            return awaitInFlight(existing);
        }
        try {
            Optional<Diagram> loaded = delegate.findById(id);
            Optional<Diagram> stored = loaded.map(CachingDiagramRepository::copyOf);
            // Có thể sơ đồ vừa đổi sang version mới giữa hai truy vấn: luôn lưu theo version của bản vừa đọc.
            stored.filter(diagram -> diagram.getVersion() != null)
                    .ifPresent(diagram -> cache.put(new Key(id, diagram.getVersion()), diagram));
            created.complete(stored);
            return stored.map(CachingDiagramRepository::copyOf);
        } catch (Throwable ex) {
            created.completeExceptionally(ex);
            throw ex;
        } finally {
            inFlight.remove(key, created);
        }
    }

    private static Optional<Diagram> awaitInFlight(CompletableFuture<Optional<Diagram>> future) {
        try {
            return future.join().map(CachingDiagramRepository::copyOf);
        } catch (CompletionException ex) {
            Throwable cause = ex.getCause();
            if (cause instanceof RuntimeException runtime) {
                throw runtime;
            }
            if (cause instanceof Error error) {
                throw error;
            }
            throw ex;
        }
    }

    @Override
    public Diagram save(Diagram diagram) {
        UUID id = diagram.getId();
        Integer previousVersion = diagram.getVersion();
        Diagram saved = delegate.save(diagram);
        if (id != null && previousVersion != null) {
            cache.invalidate(new Key(id, previousVersion));
        }
        return saved;
    }

    @Override
    public Optional<DiagramAccessInfo> findAccessInfo(UUID id) {
        return delegate.findAccessInfo(id);
    }

    @Override
    public PageResult<DiagramSummary> findByOwnerId(UUID ownerId, DiagramType diagramType, String title, int page,
                                                    int size) {
        return delegate.findByOwnerId(ownerId, diagramType, title, page, size);
    }

    @Override
    public PageResult<DiagramSummary> findPublicDiagrams(int page, int size) {
        return delegate.findPublicDiagrams(page, size);
    }

    @Override
    public void deleteById(UUID id) {
        delegate.deleteById(id);
    }

    /** Cache bên dưới, để gắn metric (hit, miss, eviction) và để test. */
    public Cache<?, ?> cache() {
        return cache;
    }

    private static boolean inTransaction() {
        return TransactionSynchronizationManager.isActualTransactionActive();
    }

    private static int weightOf(Diagram diagram) {
        long json = diagram.getData() == null ? 0 : heapBytesOf(diagram.getData().json());
        long title = heapBytesOf(diagram.getTitle());
        return (int) Math.min(Integer.MAX_VALUE, ENTRY_OVERHEAD_BYTES + json + title);
    }

    /**
     * Ước lượng sát dung lượng mảng ký tự trên JVM (Compact Strings, Java 9+):
     * 1 byte/ký tự khi thuần Latin-1 ({@code <= 0xFF}, phổ biến với JSON ASCII), 2 byte/ký tự khi có UTF-16.
     * Chỉ chạy lúc nạp/đẩy entry khỏi cache, không chạy lúc cache hit.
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

    private static Diagram copyOf(Diagram d) {
        return new Diagram(d.getId(), d.getTitle(), d.getDiagramType(), d.getData(), d.getVersion(), d.isPublic(),
                d.getOwnerId(), d.getUpdatedBy(), d.getCreatedAt(), d.getUpdatedAt());
    }

    private record Key(UUID id, int version) {
    }
}
