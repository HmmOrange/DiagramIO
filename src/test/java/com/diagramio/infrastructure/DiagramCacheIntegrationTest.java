package com.diagramio.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.awaitility.Awaitility.await;

import com.diagramio.domain.TransactionRunner;
import com.diagramio.domain.access.Caller;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramService;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.exception.DiagramNotFoundException;
import com.diagramio.domain.exception.OptimisticLockConflictException;
import com.diagramio.domain.exception.UnauthorizedException;
import com.diagramio.domain.version.DiagramVersion;
import com.diagramio.domain.version.DiagramVersionRepository;
import com.diagramio.domain.version.DiagramVersionService;
import com.diagramio.infrastructure.diagram.CachingDiagramRepository;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.diagram.RedisDiagramCacheStore;
import java.time.Clock;
import java.time.Duration;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.testcontainers.service.connection.ServiceConnection;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.TestPropertySource;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

/**
 * Cache sơ đồ Redis (ADR-006) trên PostgreSQL và Redis thật, giả lập hai instance sau Nginx (ADR-001): app (bật
 * cache) là instance 1; instance 2 bọc cùng adapter JPA và dùng chung Redis, không ai báo cho ai khi dữ liệu đổi.
 * Instance này đọc ngay sau khi instance kia ghi phải thấy trạng thái mới, kể cả quyền. Bỏ qua khi không có Docker.
 */
@SpringBootTest
@TestPropertySource(locations = "classpath:/jwt-test.properties", properties = "app.features.cache.mode=redis")
@Testcontainers(disabledWithoutDocker = true)
class DiagramCacheIntegrationTest {

    @Container
    @ServiceConnection
    static PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>("postgres:15-alpine");

    @Container
    static GenericContainer<?> redis = new GenericContainer<>("redis:7.4-alpine").withExposedPorts(6379);

    @DynamicPropertySource
    static void redisUrl(DynamicPropertyRegistry registry) {
        registry.add("app.cache.redis.url", DiagramCacheIntegrationTest::redisUrl);
    }

    /** Người dùng mẫu được seed trong V2. */
    private static final UUID SEED_USER = UUID.fromString("11111111-1111-1111-1111-111111111111");
    private static final Caller OWNER = Caller.user(SEED_USER);
    // Viết sẵn theo dạng jsonb trả về (khóa ngắn trước), để so được với dữ liệu đọc lại từ CSDL
    private static final DiagramData DATA_A = DiagramData.fromStorage("{\"edges\": [], \"nodes\": [{\"id\": \"A\"}]}");
    private static final DiagramData DATA_B = DiagramData.fromStorage("{\"edges\": [], \"nodes\": [{\"id\": \"B\"}]}");

    @Autowired
    private DiagramRepository appRepository;

    @Autowired
    private DiagramService service1;

    @Autowired
    private DiagramVersionService versions1;

    @Autowired
    private DiagramRepositoryAdapter adapter;

    @Autowired
    private DiagramVersionRepository versionRepository;

    @Autowired
    private TransactionRunner transactionRunner;

    private RedisDiagramCacheStore store2;
    private CachingDiagramRepository replica2;
    private DiagramService service2;

    @BeforeEach
    void secondInstance() {
        store2 = new RedisDiagramCacheStore(redisUrl(), Duration.ofMillis(500), Duration.ofMinutes(10));
        replica2 = new CachingDiagramRepository(adapter, store2);
        service2 = new DiagramService(replica2, UUID::randomUUID);
    }

    @AfterEach
    void closeSecondInstance() {
        store2.close();
    }

    @Test
    void appUsesTheCachingRepositoryWhenTheFlagIsOn() {
        assertThat(appRepository).isInstanceOf(CachingDiagramRepository.class);
    }

    @Test
    void diagramReadOnOneInstanceIsServedFromRedisOnTheOther() {
        Diagram created = create(true);
        service1.getDiagramById(created.getId(), Caller.anonymous());

        // Ghi Redis chạy nền: đợi tới khi instance 2 thấy entry
        await().atMost(Duration.ofSeconds(5))
                .until(() -> store2.get(created.getId(), created.getVersion()).isPresent());
        long hitsBefore = store2.hits();
        long missesBefore = store2.misses();

        Diagram seen = service2.getDiagramById(created.getId(), Caller.anonymous());

        assertThat(seen.getData()).isEqualTo(DATA_A);
        assertThat(store2.hits() - hitsBefore).isEqualTo(1);
        assertThat(store2.misses() - missesBefore).isZero();
    }

    @Test
    void updateOnOneInstanceIsSeenByTheOtherAtOnce() {
        Diagram created = create(false);
        assertThat(service2.getDiagramById(created.getId(), OWNER).getData()).isEqualTo(DATA_A);

        Diagram updated = service1.updateDiagram(created.getId(), "Renamed", DiagramType.ERD, DATA_B, null, OWNER,
                created.getVersion());

        Diagram seen = service2.getDiagramById(created.getId(), OWNER);
        assertThat(seen.getVersion()).isEqualTo(updated.getVersion()).isGreaterThan(created.getVersion());
        assertThat(seen.getData()).isEqualTo(DATA_B);
        assertThat(seen.getTitle()).isEqualTo("Renamed");
    }

    @Test
    void makingDiagramPrivateOnOneInstanceDeniesPublicReadsOnTheOther() {
        Diagram created = create(true);
        service2.getDiagramById(created.getId(), Caller.anonymous()); // nằm trong Redis

        service1.updateDiagram(created.getId(), created.getTitle(), DiagramType.ERD, DATA_A, false, OWNER,
                created.getVersion());

        assertThatThrownBy(() -> service2.getDiagramById(created.getId(), Caller.anonymous()))
                .isInstanceOf(UnauthorizedException.class);
    }

    @Test
    void deleteOnOneInstanceGives404OnTheOther() {
        Diagram created = create(true);
        service2.getDiagramById(created.getId(), Caller.anonymous());

        service1.deleteDiagram(created.getId(), OWNER);

        assertThatThrownBy(() -> service2.getDiagramById(created.getId(), Caller.anonymous()))
                .isInstanceOf(DiagramNotFoundException.class);
    }

    @Test
    void staleUpdateIsRejectedAndLeavesTheCacheCorrect() {
        Diagram created = create(false);
        service1.getDiagramById(created.getId(), OWNER);
        service2.getDiagramById(created.getId(), OWNER);
        service1.updateDiagram(created.getId(), created.getTitle(), DiagramType.ERD, DATA_B, null, OWNER,
                created.getVersion());

        // Instance 2 gửi PUT với version cũ: 409, và object bị service sửa dở không được lọt vào cache
        assertThatThrownBy(() -> service2.updateDiagram(created.getId(), "Lost", DiagramType.UML, DATA_A, null, OWNER,
                created.getVersion()))
                .isInstanceOf(OptimisticLockConflictException.class);

        for (DiagramService service : new DiagramService[] {service1, service2}) {
            Diagram seen = service.getDiagramById(created.getId(), OWNER);
            assertThat(seen.getData()).isEqualTo(DATA_B);
            assertThat(seen.getTitle()).isEqualTo(created.getTitle());
        }
    }

    @Test
    void restoreOnOneInstanceIsSeenByTheOther() {
        Diagram created = create(false);
        DiagramVersion snapshotA = versions1.createVersion(created.getId(), "A", null, OWNER);
        Diagram updated = service1.updateDiagram(created.getId(), created.getTitle(), DiagramType.ERD, DATA_B, null,
                OWNER, created.getVersion());
        assertThat(service2.getDiagramById(created.getId(), OWNER).getData()).isEqualTo(DATA_B);

        versions1.restore(created.getId(), snapshotA.id(), OWNER);

        Diagram seen = service2.getDiagramById(created.getId(), OWNER);
        assertThat(seen.getData()).isEqualTo(DATA_A);
        assertThat(seen.getVersion()).isGreaterThan(updated.getVersion());
    }

    @Test
    void restoreThroughACachedInstanceWorks() {
        DiagramVersionService versions2 = new DiagramVersionService(replica2, versionRepository, transactionRunner,
                Clock.systemUTC(), UUID::randomUUID);
        Diagram created = create(false);
        DiagramVersion snapshotA = versions2.createVersion(created.getId(), "A", null, OWNER);
        service2.updateDiagram(created.getId(), created.getTitle(), DiagramType.ERD, DATA_B, null, OWNER,
                created.getVersion());
        service2.getDiagramById(created.getId(), OWNER);

        versions2.restore(created.getId(), snapshotA.id(), OWNER);

        assertThat(service2.getDiagramById(created.getId(), OWNER).getData()).isEqualTo(DATA_A);
        assertThat(service1.getDiagramById(created.getId(), OWNER).getData()).isEqualTo(DATA_A);
    }

    @Test
    void instanceWithRedisDownStillServesReadsFromTheDatabase() {
        RedisDiagramCacheStore dead = new RedisDiagramCacheStore("redis://127.0.0.1:1", Duration.ofMillis(200),
                Duration.ofMinutes(10));
        try {
            DiagramService service3 = new DiagramService(new CachingDiagramRepository(adapter, dead), UUID::randomUUID);
            Diagram created = create(false);

            assertThat(service3.getDiagramById(created.getId(), OWNER).getData()).isEqualTo(DATA_A);
            assertThat(service3.getDiagramById(created.getId(), OWNER).getData()).isEqualTo(DATA_A);
            assertThat(dead.errors()).isPositive();
        } finally {
            dead.close();
        }
    }

    private static String redisUrl() {
        return "redis://" + redis.getHost() + ":" + redis.getMappedPort(6379);
    }

    private Diagram create(boolean isPublic) {
        Diagram diagram = new Diagram();
        diagram.setTitle("Cache test");
        diagram.setDiagramType(DiagramType.ERD);
        diagram.setData(DATA_A);
        diagram.setOwnerId(SEED_USER);
        Diagram created = service1.createDiagram(diagram);
        if (!isPublic) {
            return created;
        }
        return service1.updateDiagram(created.getId(), created.getTitle(), DiagramType.ERD, DATA_A, true, OWNER,
                created.getVersion());
    }
}
