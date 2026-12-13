package com.diagramio.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.version.DiagramVersion;
import com.diagramio.infrastructure.diagram.DiagramJpaRepository;
import com.diagramio.infrastructure.diagram.DiagramMapper;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.version.DiagramVersionJpaRepository;
import com.diagramio.infrastructure.version.DiagramVersionRepositoryAdapter;
import jakarta.persistence.EntityManager;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.jdbc.AutoConfigureTestDatabase;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.boot.testcontainers.service.connection.ServiceConnection;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

/**
 * Trên PostgreSQL thật, tắt cờ app.features.readmodel.* (đọc như upstream) phải trả đúng kết quả như khi bật
 * (ADR-026). Nhờ vậy số đo ablation chỉ khác ở chi phí đọc. Bỏ qua khi máy không có Docker.
 */
@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@Testcontainers(disabledWithoutDocker = true)
class ReadModelFlagsIntegrationTest {

    @Container
    @ServiceConnection
    static PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>("postgres:15-alpine");

    /** Người dùng mẫu được seed trong V2. */
    private static final UUID SEED_USER = UUID.fromString("11111111-1111-1111-1111-111111111111");
    private static final DiagramData DATA = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"n1\"}], \"edges\": []}");

    @Autowired
    private DiagramJpaRepository diagramJpa;

    @Autowired
    private DiagramVersionJpaRepository versionJpa;

    @Autowired
    private EntityManager entityManager;

    private final DiagramMapper mapper = new DiagramMapper();
    private DiagramRepositoryAdapter diagramsOn;
    private DiagramRepositoryAdapter diagramsOff;
    private DiagramVersionRepositoryAdapter versionsOn;
    private DiagramVersionRepositoryAdapter versionsOff;
    private Diagram withHistory;

    @BeforeEach
    void seed() {
        diagramsOn = new DiagramRepositoryAdapter(diagramJpa, mapper, ReadModelProperties.allOn());
        diagramsOff = new DiagramRepositoryAdapter(diagramJpa, mapper, ReadModelProperties.allOff());
        versionsOn = new DiagramVersionRepositoryAdapter(versionJpa, entityManager, ReadModelProperties.allOn(),
                new DataFeatureProperties(false));
        versionsOff = new DiagramVersionRepositoryAdapter(versionJpa, entityManager, ReadModelProperties.allOff(),
                new DataFeatureProperties(false));

        Instant base = Instant.now().truncatedTo(ChronoUnit.MICROS);
        // Hai sơ đồ cùng updatedAt để kiểm thứ tự phá hòa bằng id giống nhau ở cả hai cách đọc
        for (int i = 0; i < 7; i++) {
            DiagramType type = i % 2 == 0 ? DiagramType.ERD : DiagramType.UML;
            String title = i % 3 == 0 ? "Shop " + i : "Blog " + i;
            Diagram saved = diagramsOn.insert(new Diagram(UUID.randomUUID(), title, type, DATA, 1, i % 2 == 1, SEED_USER,
                    SEED_USER, base.minusSeconds(100), base.minusSeconds(i == 1 ? 2 : i)));
            if (i == 0) {
                withHistory = saved;
            }
        }
        for (int n = 1; n <= 5; n++) {
            versionsOn.save(new DiagramVersion(UUID.randomUUID(), withHistory.getId(), n, DATA, "note " + n,
                    SEED_USER, base.plusSeconds(n)));
        }
        entityManager.clear();
    }

    @Test
    void ownerListIsIdenticalForEveryFilterAndPage() {
        String[] titles = {null, "shop", "BLOG"};
        DiagramType[] types = {null, DiagramType.ERD, DiagramType.UML};
        for (String title : titles) {
            for (DiagramType type : types) {
                for (int page = 0; page < 4; page++) {
                    assertThat(diagramsOff.findByOwnerId(SEED_USER, type, title, page, 2))
                            .as("type=%s title=%s page=%d", type, title, page)
                            .isEqualTo(diagramsOn.findByOwnerId(SEED_USER, type, title, page, 2));
                }
            }
        }
    }

    @Test
    void publicListIsIdentical() {
        for (int page = 0; page < 3; page++) {
            assertThat(diagramsOff.findPublicDiagrams(page, 2)).isEqualTo(diagramsOn.findPublicDiagrams(page, 2));
        }
    }

    @Test
    void accessInfoIsIdenticalIncludingMissingDiagram() {
        assertThat(diagramsOff.findAccessInfo(withHistory.getId()))
                .isPresent()
                .isEqualTo(diagramsOn.findAccessInfo(withHistory.getId()));
        UUID missing = UUID.randomUUID();
        assertThat(diagramsOff.findAccessInfo(missing)).isEmpty();
        assertThat(diagramsOn.findAccessInfo(missing)).isEmpty();
    }

    @Test
    void versionSummariesAreIdenticalOnEveryPage() {
        for (int page = 0; page < 4; page++) {
            assertThat(versionsOff.findSummaries(withHistory.getId(), page, 2))
                    .isEqualTo(versionsOn.findSummaries(withHistory.getId(), page, 2));
        }
    }
}
