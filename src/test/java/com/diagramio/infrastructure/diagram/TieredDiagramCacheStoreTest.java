package com.diagramio.infrastructure.diagram;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

/**
 * Cache hai tầng (ADR-006): tầng gần là Caffeine thật, tầng chung là nơi lưu giả đóng vai Redis, dùng chung cho hai
 * {@link TieredDiagramCacheStore} như hai instance sau Nginx.
 */
class TieredDiagramCacheStoreTest {

    private final SharedFake shared = new SharedFake();
    private final CaffeineDiagramCacheStore local = newLocal();
    private final TieredDiagramCacheStore tiered = new TieredDiagramCacheStore(local, shared);

    @Test
    void localHitDoesNotAskTheSharedLayer() {
        Diagram diagram = diagram(1);
        tiered.put(diagram);

        assertThat(tiered.get(diagram.getId(), 1)).isPresent();

        assertThat(shared.gets.get()).isZero();
    }

    @Test
    void otherInstanceGetsItFromTheSharedLayerThenFromItsOwnMemory() {
        Diagram diagram = diagram(1);
        tiered.put(diagram);
        TieredDiagramCacheStore otherInstance = new TieredDiagramCacheStore(newLocal(), shared);

        Optional<Diagram> first = otherInstance.get(diagram.getId(), 1);
        Optional<Diagram> second = otherInstance.get(diagram.getId(), 1);

        assertThat(first).isPresent();
        assertThat(second).isPresent();
        assertThat(second.get()).isNotSameAs(first.get());
        assertThat(shared.gets.get()).isEqualTo(1);
    }

    @Test
    void missInBothLayersIsEmpty() {
        assertThat(tiered.get(UUID.randomUUID(), 1)).isEmpty();
        assertThat(shared.gets.get()).isEqualTo(1);
    }

    @Test
    void evictRemovesTheVersionFromBothLayers() {
        Diagram diagram = diagram(1);
        tiered.put(diagram);

        tiered.evict(diagram.getId(), 1);

        assertThat(local.get(diagram.getId(), 1)).isEmpty();
        assertThat(shared.get(diagram.getId(), 1)).isEmpty();
    }

    @Test
    void localLayerStillServesWhileTheSharedLayerIsDown() {
        Diagram diagram = diagram(1);
        tiered.put(diagram);
        shared.down = true;

        assertThat(tiered.get(diagram.getId(), 1)).isPresent();
        assertThat(tiered.get(UUID.randomUUID(), 1)).isEmpty();
    }

    private static CaffeineDiagramCacheStore newLocal() {
        return new CaffeineDiagramCacheStore(1_000_000, Duration.ofMinutes(10));
    }

    private static Diagram diagram(int version) {
        Instant now = Instant.parse("2026-01-01T00:00:00Z");
        return new Diagram(UUID.randomUUID(), "Title", DiagramType.UML,
                DiagramData.fromStorage("{\"nodes\": [], \"edges\": []}"), version, false, UUID.randomUUID(), null,
                now, now);
    }

    /** Giữ byte đã mã hóa như Redis; {@code down} giả lập Redis lỗi (nơi lưu thật nuốt lỗi và trả rỗng). */
    private static final class SharedFake implements DiagramCacheStore {

        final Map<String, byte[]> entries = new ConcurrentHashMap<>();
        final AtomicInteger gets = new AtomicInteger();
        volatile boolean down;

        @Override
        public Optional<Diagram> get(UUID id, int version) {
            gets.incrementAndGet();
            if (down) {
                return Optional.empty();
            }
            byte[] bytes = entries.get(RedisDiagramCacheStore.key(id, version));
            return bytes == null ? Optional.empty() : Optional.of(DiagramBinaryCodec.decode(bytes));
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
}
