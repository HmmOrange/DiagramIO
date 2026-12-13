package com.diagramio.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.IdGenerator;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.exception.DiagramNotFoundException;
import com.diagramio.domain.exception.NotFoundException;
import com.diagramio.domain.version.DiagramVersionSummary;
import com.diagramio.infrastructure.UuidV7IdGenerator;
import com.diagramio.infrastructure.diagram.DiagramJpaRepository;
import com.diagramio.infrastructure.diagram.DiagramMapper;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.version.DiagramVersionJpaRepository;
import com.diagramio.infrastructure.version.DiagramVersionRepositoryAdapter;
import jakarta.persistence.EntityManager;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.jdbc.AutoConfigureTestDatabase;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.boot.testcontainers.service.connection.ServiceConnection;
import org.springframework.jdbc.core.JdbcTemplate;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

/**
 * Cờ app.features.data.snapshot-db-copy (ADR-005): chép snapshot/restore trong DB phải cho đúng kết quả như
 * đường đọc vào app, để số đo ablation chỉ khác ở chi phí. Bỏ qua khi máy không có Docker.
 */
@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@Testcontainers(disabledWithoutDocker = true)
class SnapshotDbCopyFlagIntegrationTest {

    @Container
    @ServiceConnection
    static PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>("postgres:15-alpine");

    /** Người dùng mẫu được seed trong V2. */
    private static final UUID SEED_USER = UUID.fromString("11111111-1111-1111-1111-111111111111");
    private static final DiagramData DATA_A = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"A\"}], \"edges\": []}");
    private static final DiagramData DATA_B = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"B\"}], \"edges\": []}");

    @Autowired
    private DiagramJpaRepository diagramJpa;

    @Autowired
    private DiagramVersionJpaRepository versionJpa;

    @Autowired
    private EntityManager entityManager;

    @Autowired
    private JdbcTemplate jdbc;

    private final DiagramMapper mapper = new DiagramMapper();
    private final IdGenerator ids = new UuidV7IdGenerator();

    @Test
    void snapshotAndRestoreGiveTheSameResultInBothModes() {
        Result off = runScenario(false);
        Result on = runScenario(true);

        assertThat(on).isEqualTo(off);
        assertThat(on.finalData).contains("\"A\"");
        assertThat(on.versionNumbers).containsExactly(1, 2);
        assertThat(on.finalVersion).isEqualTo(on.versionBeforeRestore + 1);
    }

    @Test
    void dbCopyKeepsTheSnapshotUntouchedAndNullCreatorWorks() {
        DiagramVersionRepositoryAdapter versions = versions(true);
        Diagram diagram = newDiagram(DATA_A);
        DiagramVersionSummary snapshot = versions.snapshotCurrent(ids.next(), diagram.getId(), null, null, now());
        String hashBefore = hashOf(snapshot.id());

        changeData(diagram, DATA_B);
        versions.copySnapshotIntoDiagram(diagram.getId(), snapshot.id(), null, now());

        assertThat(snapshot.note()).isNull();
        assertThat(snapshot.createdBy()).isNull();
        assertThat(hashOf(snapshot.id())).isEqualTo(hashBefore);
        assertThat(jdbc.queryForObject("select updated_by from diagrams where id = ?", UUID.class, diagram.getId()))
                .isNull();
    }

    @Test
    void bothModesReportMissingDiagramAndForeignSnapshot() {
        for (boolean dbCopy : new boolean[] {false, true}) {
            DiagramVersionRepositoryAdapter versions = versions(dbCopy);
            Diagram diagram = newDiagram(DATA_A);
            Diagram other = newDiagram(DATA_B);
            DiagramVersionSummary ofOther = versions.snapshotCurrent(ids.next(), other.getId(), "x", SEED_USER, now());

            assertThatThrownBy(() -> versions.snapshotCurrent(ids.next(), UUID.randomUUID(), "x", SEED_USER, now()))
                    .as("dbCopy=%s", dbCopy).isInstanceOf(DiagramNotFoundException.class);
            assertThatThrownBy(() -> versions.copySnapshotIntoDiagram(diagram.getId(), ofOther.id(), SEED_USER, now()))
                    .as("dbCopy=%s", dbCopy).isInstanceOf(NotFoundException.class);
            assertThatThrownBy(() -> versions.lockDiagram(UUID.randomUUID()))
                    .as("dbCopy=%s", dbCopy).isInstanceOf(DiagramNotFoundException.class);
        }
    }

    /** A -> snapshot v1 -> sửa thành B -> backup v2 (B) -> restore v1: sơ đồ về A, version tăng 1. */
    private Result runScenario(boolean dbCopy) {
        DiagramVersionRepositoryAdapter versions = versions(dbCopy);
        Diagram diagram = newDiagram(DATA_A);
        UUID id = diagram.getId();

        versions.lockDiagram(id);
        DiagramVersionSummary v1 = versions.snapshotCurrent(ids.next(), id, "first", SEED_USER, now());
        changeData(diagram, DATA_B);
        int versionBeforeRestore = versions.lockDiagram(id);
        versions.snapshotCurrent(ids.next(), id, "backup", SEED_USER, now());
        versions.copySnapshotIntoDiagram(id, v1.id(), SEED_USER, now());
        entityManager.flush();
        entityManager.clear();

        Diagram restored = new DiagramRepositoryAdapter(diagramJpa, mapper, ReadModelProperties.allOn())
                .findById(id).orElseThrow();
        return new Result(restored.getData().json(), restored.getVersion(), versionBeforeRestore,
                jdbc.queryForList("select version_number from diagram_versions where diagram_id = ? order by 1",
                        Integer.class, id),
                jdbc.queryForList("select md5(data::text) from diagram_versions where diagram_id = ? order by "
                        + "version_number", String.class, id));
    }

    private record Result(String finalData, int finalVersion, int versionBeforeRestore,
                          java.util.List<Integer> versionNumbers, java.util.List<String> hashes) {
    }

    private DiagramVersionRepositoryAdapter versions(boolean dbCopy) {
        return new DiagramVersionRepositoryAdapter(versionJpa, entityManager, ReadModelProperties.allOn(),
                new DataFeatureProperties(dbCopy));
    }

    private Diagram newDiagram(DiagramData data) {
        Instant now = now();
        Diagram saved = new DiagramRepositoryAdapter(diagramJpa, mapper, ReadModelProperties.allOn())
                .insert(new Diagram(ids.next(), "copy", DiagramType.ERD, data, 1, false, SEED_USER, SEED_USER, now, now));
        entityManager.flush();
        return saved;
    }

    private void changeData(Diagram diagram, DiagramData data) {
        jdbc.update("update diagrams set data = ?::jsonb, version = version + 1 where id = ?", data.json(),
                diagram.getId());
        entityManager.clear();
    }

    private String hashOf(UUID versionId) {
        return jdbc.queryForObject("select md5(data::text) from diagram_versions where id = ?", String.class, versionId);
    }

    private static Instant now() {
        return Instant.now().truncatedTo(ChronoUnit.MICROS);
    }
}
