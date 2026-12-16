package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.DiagramAccessInfo;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramSummary;
import com.diagramio.domain.diagram.DiagramType;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/**
 * Cache sơ đồ (kèm data) bọc ngoài {@link DiagramRepository} thật (ADR-006). Domain không biết có cache:
 * {@code config} chỉ bọc khi bật {@code app.features.cache.mode}. Nơi lưu là {@link DiagramCacheStore}: bộ nhớ
 * của instance (Caffeine), Redis, hoặc cả hai tầng.
 *
 * <p><b>Khóa là (id, version), không phải id.</b> Mỗi lần đọc vẫn hỏi CSDL một truy vấn nhẹ
 * {@link DiagramRepository#findAccessInfo} (id, owner, công khai, version; không đọc data), rồi mới lấy nội dung
 * theo đúng version đó. Một version chỉ ứng với một trạng thái đã commit, nên entry không bao giờ cũ và không cần
 * báo xóa cache giữa các instance:
 * <ul>
 *   <li>instance khác vừa sửa: version mới, khóa mới, cache miss, đọc lại;</li>
 *   <li>sơ đồ bị chuyển sang riêng tư: version cũng tăng nên quyền được kiểm trên trạng thái mới;</li>
 *   <li>sơ đồ đã xóa: truy vấn nhẹ không thấy dòng nào, trả rỗng (404) dù cache còn entry cũ.</li>
 * </ul>
 * Điều kiện: mọi thay đổi dòng {@code diagrams} phải tăng {@code version} (JPA {@code @Version} làm việc này;
 * câu SQL native nào ghi bảng này cũng phải tự {@code version = version + 1}).
 *
 * <p>Không đọc hay ghi cache trong transaction: transaction có thể đã sửa dòng mà chưa commit rồi rollback, khi
 * đó (id, version) sẽ gắn với nội dung không bao giờ tồn tại. Đọc trong transaction (khôi phục, tạo phiên bản)
 * hiếm, nên đi thẳng CSDL.
 *
 * <p>Nhiều request cùng miss một khóa trên một instance thì chỉ một request đọc CSDL, các request kia chờ kết quả
 * đó (single-flight), để một sơ đồ hot vừa bị sửa không kéo cả loạt request cùng đọc data từ CSDL.
 */
public class CachingDiagramRepository implements DiagramRepository {

    private final DiagramRepository delegate;
    private final DiagramCacheStore store;
    private final ConcurrentHashMap<Key, CompletableFuture<Optional<Diagram>>> inFlight = new ConcurrentHashMap<>();

    public CachingDiagramRepository(DiagramRepository delegate, DiagramCacheStore store) {
        this.delegate = Objects.requireNonNull(delegate, "delegate");
        this.store = Objects.requireNonNull(store, "store");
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
        return version == null ? delegate.findById(id) : findById(id, version);
    }

    @Override
    public Optional<Diagram> findById(UUID id, int expectedVersion) {
        if (inTransaction()) {
            return delegate.findById(id);
        }
        Optional<Diagram> cached = store.get(id, expectedVersion);
        if (cached.isPresent()) {
            return cached;
        }
        Key key = new Key(id, expectedVersion);
        CompletableFuture<Optional<Diagram>> created = new CompletableFuture<>();
        CompletableFuture<Optional<Diagram>> existing = inFlight.putIfAbsent(key, created);
        if (existing != null) {
            return awaitInFlight(existing);
        }
        try {
            Optional<Diagram> loaded = delegate.findById(id);
            // Sơ đồ có thể vừa sang version mới giữa hai truy vấn: store lưu theo version của chính bản vừa đọc.
            loaded.ifPresent(store::put);
            created.complete(loaded);
            return loaded;
        } catch (Throwable ex) {
            created.completeExceptionally(ex);
            throw ex;
        } finally {
            inFlight.remove(key, created);
        }
    }

    /** Request chờ nhận một bản sao riêng: service sửa thẳng object nhận được (cập nhật, khôi phục). */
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

    /** Sơ đồ mới chưa có trong cache; lần đọc đầu sẽ nạp. */
    @Override
    public Diagram insert(Diagram diagram) {
        return delegate.insert(diagram);
    }

    @Override
    public Diagram save(Diagram diagram) {
        UUID id = diagram.getId();
        Integer previousVersion = diagram.getVersion();
        Diagram saved = delegate.save(diagram);
        if (id != null && previousVersion != null) {
            store.evict(id, previousVersion);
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

    private static boolean inTransaction() {
        return TransactionSynchronizationManager.isActualTransactionActive();
    }

    private static Diagram copyOf(Diagram d) {
        return new Diagram(d.getId(), d.getTitle(), d.getDiagramType(), d.getData(), d.getVersion(), d.isPublic(),
                d.getOwnerId(), d.getUpdatedBy(), d.getCreatedAt(), d.getUpdatedAt());
    }

    private record Key(UUID id, int version) {
    }
}
