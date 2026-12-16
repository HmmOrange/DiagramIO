package com.diagramio.infrastructure.diagram;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.Caller;
import com.diagramio.domain.access.DiagramAccess;
import com.diagramio.domain.access.DiagramAccessInfo;
import com.diagramio.domain.access.Permission;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramService;
import com.diagramio.domain.diagram.DiagramSummary;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.exception.ForbiddenException;
import com.diagramio.domain.exception.UnauthorizedException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/**
 * Cache sơ đồ theo (id, version) (ADR-006), trên CSDL giả đếm số lần đọc cả data và nơi lưu giả giữ byte như Redis.
 * Hai {@link CachingDiagramRepository} dùng chung một nơi lưu đóng vai hai instance sau Nginx.
 */
class CachingDiagramRepositoryTest {

    private static final UUID OWNER = UUID.randomUUID();
    private static final DiagramData DATA_V1 = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"v1\"}], \"edges\": []}");
    private static final DiagramData DATA_V2 = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"v2\"}], \"edges\": []}");

    private final FakeDiagramRepository db = new FakeDiagramRepository();
    private final FakeStore store = new FakeStore();
    private final CachingDiagramRepository repository = new CachingDiagramRepository(db, store);

    @AfterEach
    void endTransaction() {
        if (TransactionSynchronizationManager.isActualTransactionActive()) {
            TransactionSynchronizationManager.setActualTransactionActive(false);
        }
    }

    @Test
    void secondReadOfSameVersionComesFromCache() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));

        Diagram first = repository.findById(stored.getId()).orElseThrow();
        Diagram second = repository.findById(stored.getId()).orElseThrow();

        assertThat(db.fullReads.get()).isEqualTo(1);
        assertThat(db.accessReads.get()).isEqualTo(2);
        assertThat(second).usingRecursiveComparison().isEqualTo(first).isEqualTo(stored);
    }

    @Test
    void secondInstanceReadsWhatTheFirstCached() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        CachingDiagramRepository otherInstance = new CachingDiagramRepository(db, store);

        repository.findById(stored.getId());
        Diagram fromOther = otherInstance.findById(stored.getId()).orElseThrow();

        assertThat(fromOther.getData()).isEqualTo(DATA_V1);
        assertThat(db.fullReads.get()).isEqualTo(1);
    }

    @Test
    void changeMadeElsewhereIsSeenOnTheNextRead() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        repository.findById(stored.getId());

        // Instance khác sửa sơ đồ: chỉ CSDL đổi, không ai xóa entry cũ trong cache
        db.rows.put(stored.getId(), diagram(stored.getId(), 2, false, DATA_V2));

        assertThat(repository.findById(stored.getId())).get()
                .extracting(Diagram::getVersion, Diagram::getData)
                .containsExactly(2, DATA_V2);
        assertThat(db.fullReads.get()).isEqualTo(2);
    }

    @Test
    void privacyChangeMadeElsewhereIsSeenImmediately() {
        Diagram stored = db.insert(diagram(1, true, DATA_V1));
        repository.findById(stored.getId());

        db.rows.put(stored.getId(), diagram(stored.getId(), 2, false, DATA_V1));

        assertThat(repository.findById(stored.getId()).orElseThrow().accessInfo().isPublic()).isFalse();
    }

    @Test
    void deletedDiagramIsNotServedFromCache() {
        Diagram stored = db.insert(diagram(1, true, DATA_V1));
        repository.findById(stored.getId());

        db.rows.remove(stored.getId());

        assertThat(repository.findById(stored.getId())).isEmpty();
        assertThat(store.entries).isNotEmpty();
    }

    @Test
    void callerMutatingTheResultDoesNotChangeTheCache() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        Diagram first = repository.findById(stored.getId()).orElseThrow();

        // Như updateDiagram: sửa thẳng object nhận được, rồi lưu thất bại (409)
        first.replaceContent(DATA_V2, OWNER, Instant.now());
        first.setPublic(true);

        Diagram again = repository.findById(stored.getId()).orElseThrow();
        assertThat(again.getData()).isEqualTo(DATA_V1);
        assertThat(again.isPublic()).isFalse();
        assertThat(db.fullReads.get()).isEqualTo(1);
    }

    @Test
    void savingDropsTheEntryOfThePreviousVersion() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        Diagram current = repository.findById(stored.getId()).orElseThrow();
        assertThat(store.entries).containsOnlyKeys(RedisDiagramCacheStore.key(stored.getId(), 1));

        current.replaceContent(DATA_V2, OWNER, Instant.now());
        repository.save(current);

        assertThat(store.entries).isEmpty();
        assertThat(repository.findById(stored.getId())).get().extracting(Diagram::getData).isEqualTo(DATA_V2);
    }

    @Test
    void readsInsideTransactionNeitherUseNorFillTheCache() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));

        TransactionSynchronizationManager.setActualTransactionActive(true);
        repository.findById(stored.getId());
        repository.findById(stored.getId());
        assertThat(db.fullReads.get()).isEqualTo(2);
        assertThat(store.entries).isEmpty();
        assertThat(store.gets.get()).isZero();
    }

    @Test
    void unavailableStoreFallsBackToTheDatabase() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        store.down = true;

        assertThat(repository.findById(stored.getId())).get().extracting(Diagram::getData).isEqualTo(DATA_V1);
        assertThat(repository.findById(stored.getId())).get().extracting(Diagram::getData).isEqualTo(DATA_V1);
        assertThat(db.fullReads.get()).isEqualTo(2);

        store.down = false;
        repository.findById(stored.getId());
        repository.findById(stored.getId());
        assertThat(db.fullReads.get()).isEqualTo(3);
    }

    @Test
    void missingDiagramIsEmpty() {
        assertThat(repository.findById(UUID.randomUUID())).isEmpty();
        assertThat(db.fullReads.get()).isZero();
        assertThat(store.gets.get()).isZero();
    }

    @Test
    void findByIdWithKnownVersionSkipsExtraAccessQuery() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        repository.findById(stored.getId());
        int accessAfterWarm = db.accessReads.get();

        Diagram hit = repository.findById(stored.getId(), 1).orElseThrow();

        assertThat(hit.getData()).isEqualTo(DATA_V1);
        assertThat(db.accessReads.get()).isEqualTo(accessAfterWarm);
        assertThat(db.fullReads.get()).isEqualTo(1);
    }

    @Test
    void concurrentMissesForSameVersionLoadFromDatabaseOnlyOnce() throws Exception {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        CountDownLatch enteredLoader = new CountDownLatch(1);
        CountDownLatch releaseLoader = new CountDownLatch(1);
        db.beforeFullRead = () -> {
            enteredLoader.countDown();
            await(releaseLoader);
        };

        int threads = 8;
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        try {
            List<Future<Diagram>> futures = new ArrayList<>();
            futures.add(pool.submit(() -> repository.findById(stored.getId(), 1).orElseThrow()));
            assertThat(enteredLoader.await(5, TimeUnit.SECONDS)).isTrue();
            for (int i = 1; i < threads; i++) {
                futures.add(pool.submit(() -> repository.findById(stored.getId(), 1).orElseThrow()));
            }
            // Đợi ngắn để các luồng khác chạm vào cùng khóa (id, 1) trước khi thả luồng đang đọc CSDL
            Thread.sleep(50);
            releaseLoader.countDown();

            List<Diagram> results = new ArrayList<>();
            for (Future<Diagram> future : futures) {
                results.add(future.get(5, TimeUnit.SECONDS));
            }
            assertThat(results).allSatisfy(d -> assertThat(d.getData()).isEqualTo(DATA_V1));
            // Mỗi request nhận object riêng, vì service sửa thẳng object nhận được
            Set<Diagram> distinctObjects = Collections.newSetFromMap(new IdentityHashMap<>());
            distinctObjects.addAll(results);
            assertThat(distinctObjects).hasSize(threads);
        } finally {
            pool.shutdownNow();
        }
        assertThat(db.fullReads.get()).isEqualTo(1);
    }

    @Test
    void concurrentMissesPropagateFailureWithoutHangingAndCleanUpInFlight() throws Exception {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        CountDownLatch enteredLoader = new CountDownLatch(1);
        CountDownLatch releaseLoader = new CountDownLatch(1);
        db.beforeFullRead = () -> {
            enteredLoader.countDown();
            await(releaseLoader);
            throw new IllegalStateException("db timeout");
        };

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<Optional<Diagram>> first = pool.submit(() -> repository.findById(stored.getId(), 1));
            assertThat(enteredLoader.await(5, TimeUnit.SECONDS)).isTrue();
            Future<Optional<Diagram>> second = pool.submit(() -> repository.findById(stored.getId(), 1));
            Thread.sleep(50);
            releaseLoader.countDown();

            assertThatThrownBy(() -> first.get(5, TimeUnit.SECONDS))
                    .isInstanceOf(ExecutionException.class)
                    .hasCauseInstanceOf(IllegalStateException.class);
            assertThatThrownBy(() -> second.get(5, TimeUnit.SECONDS))
                    .isInstanceOf(ExecutionException.class)
                    .hasCauseInstanceOf(IllegalStateException.class);
        } finally {
            pool.shutdownNow();
        }

        // Sau khi lỗi, lượt đọc kế tiếp thành công bình thường
        db.beforeFullRead = null;
        assertThat(repository.findById(stored.getId(), 1)).get().extracting(Diagram::getData).isEqualTo(DATA_V1);
    }

    @Test
    void versionChangingBetweenAccessCheckAndLoadDoesNotPoisonOldKey() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        db.beforeFullRead = () -> {
            db.rows.put(stored.getId(), diagram(stored.getId(), 2, false, DATA_V2));
            db.beforeFullRead = null;
        };

        Diagram loaded = repository.findById(stored.getId(), 1).orElseThrow();

        assertThat(loaded.getVersion()).isEqualTo(2);
        assertThat(loaded.getData()).isEqualTo(DATA_V2);
        // Khóa version 1 không bị gắn nhầm nội dung version 2; khóa version 2 đã được lưu
        assertThat(store.entries).containsOnlyKeys(RedisDiagramCacheStore.key(stored.getId(), 2));
        assertThat(repository.findById(stored.getId(), 2)).get().extracting(Diagram::getData).isEqualTo(DATA_V2);
        assertThat(db.fullReads.get()).isEqualTo(1);
    }

    @Test
    void unauthorizedReadDoesNotLoadDataOrPolluteCache() {
        Diagram stored = db.insert(diagram(1, false, DATA_V1));
        DiagramAccess access = new DiagramAccess(repository);

        assertThatThrownBy(() -> access.require(stored.getId(), Caller.anonymous(), Permission.VIEW))
                .isInstanceOf(UnauthorizedException.class);
        assertThatThrownBy(() -> access.require(stored.getId(), Caller.user(UUID.randomUUID()), Permission.VIEW))
                .isInstanceOf(ForbiddenException.class);

        assertThat(db.accessReads.get()).isEqualTo(2);
        assertThat(db.fullReads.get()).isZero();
        assertThat(store.gets.get()).isZero();
        assertThat(store.entries).isEmpty();
    }

    @Test
    void accessRechecksPermissionIfDiagramBecomesPrivateBetweenQueries() {
        Diagram stored = db.insert(diagram(1, true, DATA_V1));
        DiagramAccess access = new DiagramAccess(repository);
        db.beforeFullRead = () -> {
            db.rows.put(stored.getId(), diagram(stored.getId(), 2, false, DATA_V1));
            db.beforeFullRead = null;
        };

        assertThatThrownBy(() -> access.require(stored.getId(), Caller.anonymous(), Permission.VIEW))
                .isInstanceOf(UnauthorizedException.class);
    }

    @Test
    void unauthorizedUpdateDoesNotLoadDataOrPolluteCache() {
        Diagram stored = db.insert(diagram(2, false, DATA_V2));
        DiagramService service = new DiagramService(repository, UUID::randomUUID);

        assertThatThrownBy(() -> service.updateDiagram(stored.getId(), "Hacked", DiagramType.ERD, DATA_V1, null,
                Caller.user(UUID.randomUUID()), 2))
                .isInstanceOf(ForbiddenException.class);

        assertThat(db.accessReads.get()).isEqualTo(1);
        assertThat(db.fullReads.get()).isZero();
        assertThat(store.entries).isEmpty();
    }

    private static void await(CountDownLatch latch) {
        try {
            latch.await(5, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    private static Diagram diagram(int version, boolean isPublic, DiagramData data) {
        return diagram(null, version, isPublic, data);
    }

    private static Diagram diagram(UUID id, int version, boolean isPublic, DiagramData data) {
        Instant now = Instant.parse("2026-12-13T10:00:00Z");
        return new Diagram(id, "ERD", DiagramType.ERD, data, version, isPublic, OWNER, OWNER, now, now);
    }

    /** Nơi lưu giả giữ byte như Redis (qua cùng codec), có thể giả lập Redis chết. */
    private static final class FakeStore implements DiagramCacheStore {

        final Map<String, byte[]> entries = new ConcurrentHashMap<>();
        final AtomicInteger gets = new AtomicInteger();
        volatile boolean down;

        @Override
        public Optional<Diagram> get(UUID id, int version) {
            gets.incrementAndGet();
            if (down) {
                return Optional.empty();
            }
            return Optional.ofNullable(entries.get(RedisDiagramCacheStore.key(id, version)))
                    .map(DiagramBinaryCodec::decode);
        }

        @Override
        public void put(Diagram diagram) {
            if (!down) {
                entries.put(RedisDiagramCacheStore.key(diagram.getId(), diagram.getVersion()),
                        DiagramBinaryCodec.encode(diagram));
            }
        }

        @Override
        public void evict(UUID id, int version) {
            entries.remove(RedisDiagramCacheStore.key(id, version));
        }
    }

    /** CSDL giả: lưu bản sao như CSDL thật, save tăng version như @Version. */
    private static final class FakeDiagramRepository implements DiagramRepository {

        final Map<UUID, Diagram> rows = new ConcurrentHashMap<>();
        final AtomicInteger fullReads = new AtomicInteger();
        final AtomicInteger accessReads = new AtomicInteger();
        volatile Runnable beforeFullRead;

        @Override
        public Diagram insert(Diagram diagram) {
            if (diagram.getId() == null) {
                diagram.setId(UUID.randomUUID());
            }
            rows.put(diagram.getId(), copy(diagram));
            return diagram;
        }

        @Override
        public Diagram save(Diagram diagram) {
            Diagram saved = copy(diagram);
            saved.setVersion(diagram.getVersion() + 1);
            rows.put(saved.getId(), saved);
            return copy(saved);
        }

        @Override
        public Optional<Diagram> findById(UUID id) {
            Runnable hook = beforeFullRead;
            if (hook != null) {
                hook.run();
            }
            fullReads.incrementAndGet();
            return Optional.ofNullable(rows.get(id)).map(FakeDiagramRepository::copy);
        }

        @Override
        public Optional<DiagramAccessInfo> findAccessInfo(UUID id) {
            accessReads.incrementAndGet();
            return Optional.ofNullable(rows.get(id)).map(Diagram::accessInfo);
        }

        @Override
        public PageResult<DiagramSummary> findByOwnerId(UUID ownerId, DiagramType diagramType, String title,
                                                        int page, int size) {
            throw new UnsupportedOperationException();
        }

        @Override
        public PageResult<DiagramSummary> findPublicDiagrams(int page, int size) {
            throw new UnsupportedOperationException();
        }

        @Override
        public void deleteById(UUID id) {
            rows.remove(id);
        }

        private static Diagram copy(Diagram d) {
            return new Diagram(d.getId(), d.getTitle(), d.getDiagramType(), d.getData(), d.getVersion(),
                    d.isPublic(), d.getOwnerId(), d.getUpdatedBy(), d.getCreatedAt(), d.getUpdatedAt());
        }
    }
}
