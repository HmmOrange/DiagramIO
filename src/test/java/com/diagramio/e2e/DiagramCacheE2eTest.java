package com.diagramio.e2e;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.fasterxml.jackson.databind.JsonNode;
import io.micrometer.core.instrument.MeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.TestPropertySource;
import org.testcontainers.containers.GenericContainer;

/**
 * Bật cache sơ đồ Redis (ADR-006) và đi qua HTTP: đọc lặp lại trúng cache, còn mọi thay đổi (sửa, đổi công khai,
 * khôi phục, xóa) đều thấy ngay ở lần đọc sau với đúng mã trạng thái như khi tắt cache. Lớp con chạy lại cùng các
 * kịch bản với {@code caffeine} và {@code tiered}.
 */
@TestPropertySource(properties = "app.features.cache.mode=redis")
class DiagramCacheE2eTest extends E2eTestBase {

    // Như PostgreSQL ở E2eTestBase: khởi động một lần trong static block, thiếu Docker thì báo lỗi rõ ràng
    static final GenericContainer<?> redis = new GenericContainer<>("redis:7.4-alpine").withExposedPorts(6379);

    static {
        redis.start();
    }

    @DynamicPropertySource
    static void redisUrl(DynamicPropertyRegistry registry) {
        registry.add("app.cache.redis.url", () -> "redis://" + redis.getHost() + ":" + redis.getMappedPort(6379));
    }

    @Autowired
    private DiagramRepository diagramRepository;

    @Autowired
    private MeterRegistry meterRegistry;

    @Test
    void repeatedReadsHitTheCacheAndReturnTheSameBody() throws InterruptedException {
        assertThat(diagramRepository).isInstanceOf(CachingDiagramRepository.class);
        Actor owner = registerAndLogin();
        String id = createDiagramId(owner);
        setData(owner, id, dataWith("cached"));
        double hitsBefore = gets("hit");

        JsonNode first = getDiagram(owner, id);
        JsonNode second = waitForHit(owner, id, hitsBefore);
        JsonNode third = getDiagram(owner, id);

        assertThat(second).isEqualTo(first);
        assertThat(third).isEqualTo(first);
        assertThat(first.path("data")).isEqualTo(dataWith("cached"));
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
        double before = gets("hit") + gets("miss");

        assertError(get(API + "/diagrams/" + id).send(), 401);
        assertError(get(API + "/diagrams/" + id).as(registerAndLogin()).send(), 403);

        assertThat(gets("hit") + gets("miss")).isEqualTo(before);
        assertThat(meterRegistry.find("diagramio.cache.failures").tag("cache", "diagram").meters())
                .hasSize(usesRedis() ? 2 : 0);
    }

    /** Ghi Redis chạy nền: đọc lại tới khi một lượt trúng cache. */
    private JsonNode waitForHit(Actor owner, String id, double hitsBefore) throws InterruptedException {
        for (int i = 0; i < 50; i++) {
            JsonNode body = getDiagram(owner, id);
            if (gets("hit") > hitsBefore) {
                return body;
            }
            Thread.sleep(100);
        }
        throw new AssertionError("không có lượt nào trúng cache");
    }

    /** Cộng mọi tầng cache (nhãn layer) của một kết quả hit hay miss. */
    private double gets(String result) {
        return meterRegistry.find("cache.gets").tag("cache", "diagram").tag("result", result).meters().stream()
                .mapToDouble(meter -> meter.measure().iterator().next().getValue())
                .sum();
    }

    protected boolean usesRedis() {
        return true;
    }
}
