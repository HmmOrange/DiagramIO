package com.diagramio.infrastructure.diagram;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import io.lettuce.core.RedisClient;
import io.lettuce.core.api.StatefulRedisConnection;
import java.time.Duration;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

/** Nơi lưu Redis của cache sơ đồ (ADR-006) trên Redis thật. Bỏ qua khi không có Docker. */
@Testcontainers(disabledWithoutDocker = true)
class RedisDiagramCacheStoreTest {

    @Container
    static GenericContainer<?> redis = new GenericContainer<>("redis:7.4-alpine").withExposedPorts(6379);

    private static final DiagramData DATA = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"sơ đồ\"}], \"edges\": []}");

    private RedisDiagramCacheStore store;
    private RedisClient admin;
    private StatefulRedisConnection<String, String> adminConnection;

    @BeforeEach
    void setUp() {
        store = new RedisDiagramCacheStore(url(), Duration.ofMillis(500), Duration.ofMinutes(10));
        admin = RedisClient.create(url());
        adminConnection = admin.connect();
        adminConnection.sync().flushall();
    }

    @AfterEach
    void tearDown() {
        store.close();
        adminConnection.close();
        admin.shutdown();
    }

    @Test
    void storedDiagramIsReadBackWithTtlUnderVersionedKey() {
        Diagram diagram = diagram(UUID.randomUUID(), 3);

        store.put(diagram);

        String key = "diagram:" + diagram.getId() + ":v3";
        await().atMost(Duration.ofSeconds(5)).until(() -> adminConnection.sync().exists(key) == 1);
        assertThat(adminConnection.sync().pttl(key)).isBetween(1L, Duration.ofMinutes(10).toMillis());
        assertThat(store.get(diagram.getId(), 3)).get().usingRecursiveComparison().isEqualTo(diagram);
        assertThat(store.get(diagram.getId(), 4)).isEmpty();
        assertThat(store.hits()).isEqualTo(1);
        assertThat(store.misses()).isEqualTo(1);
    }

    @Test
    void evictRemovesOnlyThatVersion() {
        UUID id = UUID.randomUUID();
        store.put(diagram(id, 1));
        store.put(diagram(id, 2));
        await().atMost(Duration.ofSeconds(5)).until(() -> adminConnection.sync().dbsize() == 2);

        store.evict(id, 1);

        await().atMost(Duration.ofSeconds(5)).until(() -> store.get(id, 1).isEmpty());
        assertThat(store.get(id, 2)).isPresent();
    }

    @Test
    void entryOfAnotherFormatOrCorruptedIsTreatedAsMissWithoutThrowing() {
        UUID id = UUID.randomUUID();
        adminConnection.sync().set(RedisDiagramCacheStore.key(id, 1), "cold-format");
        adminConnection.sync().set(RedisDiagramCacheStore.key(id, 2), "\u0001");

        assertThat(store.get(id, 1)).isEmpty();
        assertThat(store.get(id, 2)).isEmpty();
        // Một entry hỏng không làm cả Redis bị bỏ qua
        assertThat(store.bypassed()).isZero();
        store.put(diagram(id, 3));
        await().atMost(Duration.ofSeconds(5)).until(() -> store.get(id, 3).isPresent());
    }

    @Test
    void unreachableRedisIsAMissAndIsSkippedForAWhile() {
        RedisDiagramCacheStore dead = new RedisDiagramCacheStore("redis://127.0.0.1:1", Duration.ofMillis(200),
                Duration.ofMinutes(10));
        try {
            UUID id = UUID.randomUUID();
            assertThat(dead.get(id, 1)).isEmpty();
            dead.put(diagram(id, 1));
            assertThat(dead.get(id, 1)).isEmpty();

            assertThat(dead.errors()).isEqualTo(1);
            assertThat(dead.bypassed()).isEqualTo(1);
        } finally {
            dead.close();
        }
    }

    private static String url() {
        return "redis://" + redis.getHost() + ":" + redis.getMappedPort(6379);
    }

    private static Diagram diagram(UUID id, int version) {
        Instant created = Instant.parse("2026-12-13T10:00:00.123456Z");
        return new Diagram(id, "Sơ đồ ERD", DiagramType.ERD, DATA, version, true, UUID.randomUUID(), null, created,
                created.plusSeconds(60));
    }
}
