package com.diagramio.e2e;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.fasterxml.jackson.databind.JsonNode;
import com.github.benmanes.caffeine.cache.stats.CacheStats;
import io.micrometer.core.instrument.MeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.context.TestPropertySource;

/**
 * Bật cache sơ đồ (ADR-006) và đi qua HTTP: đọc lặp lại trúng cache, còn mọi thay đổi (sửa, đổi công khai,
 * khôi phục, xóa) đều thấy ngay ở lần đọc sau với đúng mã trạng thái như khi tắt cache.
 */
@TestPropertySource(properties = "app.features.cache.mode=caffeine")
class DiagramCacheE2eTest extends E2eTestBase {

    @Autowired
    private DiagramRepository diagramRepository;

    @Autowired
    private MeterRegistry meterRegistry;

    @Test
    void repeatedReadsHitTheCacheAndReturnTheSameBody() {
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        setData(owner, id, dataWith("cached"));
        CacheStats before = stats();

        JsonNode first = getDiagram(owner, id);
        JsonNode second = getDiagram(owner, id);
        JsonNode third = getDiagram(owner, id);

        assertThat(second).isEqualTo(first);
        assertThat(third).isEqualTo(first);
        assertThat(first.path("data")).isEqualTo(dataWith("cached"));
        assertThat(stats().minus(before).hitCount()).isGreaterThanOrEqualTo(2);
    }

    @Test
    void updateIsVisibleOnTheNextRead() {
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        getDiagram(owner, id);

        JsonNode updated = setData(owner, id, dataWith("new"));

        JsonNode read = getDiagram(owner, id);
        assertThat(read.path("version").asInt()).isEqualTo(updated.path("version").asInt());
        assertThat(read.path("data")).isEqualTo(dataWith("new"));
    }

    @Test
    void makingDiagramPrivateDeniesAnonymousReadsAtOnce() {
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        setPublic(owner, id, true);
        assertStatus(get(API + "/diagrams/" + id).send(), 200);
        assertStatus(get(API + "/diagrams/" + id).send(), 200);

        setPublic(owner, id, false);

        assertError(get(API + "/diagrams/" + id).send(), 401);
        assertError(get(API + "/diagrams/" + id).as(registerAndLogin()).send(), 403);
    }

    @Test
    void staleUpdateGets409AndTheStoredDiagramStaysUnchanged() {
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        JsonNode v1 = getDiagram(owner, id);
        setData(owner, id, dataWith("winner"));

        Res stale = updateDiagram(owner, id, "Loser", "UML", v1.path("version").asInt(), dataWith("loser"), null);

        assertError(stale, 409);
        JsonNode read = getDiagram(owner, id);
        assertThat(read.path("data")).isEqualTo(dataWith("winner"));
        assertThat(read.path("title").asText()).isEqualTo(v1.path("title").asText());
    }

    @Test
    void restoreIsVisibleOnTheNextRead() {
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        setData(owner, id, dataWith("A"));
        JsonNode versionA = createVersion(owner, id, "A");
        setData(owner, id, dataWith("B"));
        assertThat(getDiagram(owner, id).path("data")).isEqualTo(dataWith("B"));

        Res restore = post(API + "/diagrams/" + id + "/versions/" + versionA.path("id").asText() + "/restore")
                .bearer(owner.accessToken()).send();

        assertStatus(restore, 200);
        assertThat(getDiagram(owner, id).path("data")).isEqualTo(dataWith("A"));
    }

    @Test
    void deletedDiagramIs404EvenAfterBeingCached() {
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        getDiagram(owner, id);
        getDiagram(owner, id);

        assertStatus(delete(API + "/diagrams/" + id).bearer(owner.accessToken()).send(), 204);

        assertError(get(API + "/diagrams/" + id).as(owner).send(), 404);
    }

    @Test
    void unauthorizedReadDoesNotTouchCacheAndMetricsAreBound() {
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        CacheStats before = stats();

        assertError(get(API + "/diagrams/" + id).send(), 401);
        assertError(get(API + "/diagrams/" + id).as(registerAndLogin()).send(), 403);

        CacheStats delta = stats().minus(before);
        assertThat(delta.requestCount()).isZero();
        assertThat(meterRegistry.find("cache.gets").tag("cache", "diagram").meters()).isNotEmpty();
        assertThat(meterRegistry.find("diagramio.cache.weight").tag("cache", "diagram").gauge()).isNotNull();
    }

    private CacheStats stats() {
        assertThat(diagramRepository).isInstanceOf(CachingDiagramRepository.class);
        return ((CachingDiagramRepository) diagramRepository).cache().stats();
    }
}
