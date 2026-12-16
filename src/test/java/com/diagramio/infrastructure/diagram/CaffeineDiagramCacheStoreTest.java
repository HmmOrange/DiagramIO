package com.diagramio.infrastructure.diagram;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import java.time.Duration;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;

/** Cache sơ đồ trong bộ nhớ instance (ADR-006): khóa (id, version), trả bản sao, giới hạn theo byte. */
class CaffeineDiagramCacheStoreTest {

    private final CaffeineDiagramCacheStore store = new CaffeineDiagramCacheStore(1_000_000, Duration.ofMinutes(10));

    @Test
    void returnsAPrivateCopyForTheExactVersion() {
        Diagram original = diagram(UUID.randomUUID(), 3, "{\"nodes\": [], \"edges\": []}");
        store.put(original);
        original.setTitle("changed after put");

        Diagram first = store.get(original.getId(), 3).orElseThrow();
        first.setTitle("changed by a service");
        Diagram second = store.get(original.getId(), 3).orElseThrow();

        assertThat(second).isNotSameAs(first);
        assertThat(second.getTitle()).isEqualTo("Title");
        assertThat(second.getData()).isEqualTo(original.getData());
        assertThat(store.get(original.getId(), 2)).isEmpty();
        assertThat(store.get(original.getId(), 4)).isEmpty();
    }

    @Test
    void evictRemovesOnlyThatVersion() {
        UUID id = UUID.randomUUID();
        store.put(diagram(id, 1, "{\"nodes\": [], \"edges\": []}"));
        store.put(diagram(id, 2, "{\"nodes\": [], \"edges\": []}"));

        store.evict(id, 1);

        assertThat(store.get(id, 1)).isEmpty();
        assertThat(store.get(id, 2)).isPresent();
    }

    @Test
    void diagramWithoutIdOrVersionIsNotStored() {
        store.put(diagram(null, 1, "{\"nodes\": [], \"edges\": []}"));
        store.put(diagram(UUID.randomUUID(), null, "{\"nodes\": [], \"edges\": []}"));

        assertThat(store.cache().estimatedSize()).isZero();
    }

    @Test
    void sizeLimitIsCountedInBytesOfJson() {
        CaffeineDiagramCacheStore small = new CaffeineDiagramCacheStore(30_000, Duration.ofMinutes(10));
        String json = "{\"nodes\": [{\"label\": \"" + "x".repeat(10_000) + "\"}], \"edges\": []}";
        for (int i = 0; i < 10; i++) {
            small.put(diagram(UUID.randomUUID(), 1, json));
        }
        small.cache().cleanUp();

        // Mỗi entry khoảng 10 KB: giới hạn 30 KB chỉ giữ được vài entry
        assertThat(small.cache().estimatedSize()).isBetween(1L, 3L);
        assertThat(small.cache().policy().eviction().orElseThrow().weightedSize().orElseThrow()).isLessThanOrEqualTo(30_000);
    }

    private static Diagram diagram(UUID id, Integer version, String json) {
        Instant now = Instant.parse("2026-01-01T00:00:00Z");
        return new Diagram(id, "Title", DiagramType.ERD, DiagramData.fromStorage(json), version, false,
                UUID.randomUUID(), null, now, now);
    }
}
