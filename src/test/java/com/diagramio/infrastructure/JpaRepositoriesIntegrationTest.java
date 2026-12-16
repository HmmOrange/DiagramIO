package com.diagramio.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.DiagramAccessInfo;
import com.diagramio.domain.access.ShareRole;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramSummary;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.exception.ConflictException;
import com.diagramio.domain.exception.OptimisticLockConflictException;
import com.diagramio.domain.share.DiagramShare;
import com.diagramio.domain.version.DiagramVersion;
import com.diagramio.domain.version.DiagramVersionSummary;
import com.diagramio.infrastructure.diagram.DiagramMapper;
import com.diagramio.infrastructure.diagram.DiagramRepositoryAdapter;
import com.diagramio.infrastructure.share.DiagramShareMapper;
import com.diagramio.infrastructure.share.DiagramShareRepositoryAdapter;
import com.diagramio.infrastructure.version.DiagramVersionRepositoryAdapter;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.autoconfigure.jdbc.AutoConfigureTestDatabase;
import org.springframework.boot.test.autoconfigure.orm.jpa.DataJpaTest;
import org.springframework.boot.testcontainers.service.connection.ServiceConnection;
import org.springframework.context.annotation.Import;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

/**
 * Chạy Flyway + Hibernate (ddl-auto: validate) trên PostgreSQL thật.
 * Bỏ qua khi máy không có Docker.
 */
@DataJpaTest
@AutoConfigureTestDatabase(replace = AutoConfigureTestDatabase.Replace.NONE)
@Import({DiagramRepositoryAdapter.class, DiagramMapper.class, DiagramVersionRepositoryAdapter.class,
        DiagramShareRepositoryAdapter.class, DiagramShareMapper.class})
@EnableConfigurationProperties({ReadModelProperties.class, DataFeatureProperties.class})
@Testcontainers(disabledWithoutDocker = true)
class JpaRepositoriesIntegrationTest {

    @Container
    @ServiceConnection
    static PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>("postgres:15-alpine");

    /** Người dùng mẫu được seed trong V2. */
    private static final UUID SEED_USER = UUID.fromString("11111111-1111-1111-1111-111111111111");
    private static final DiagramData DATA = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"n1\"}], \"edges\": []}");

    @Autowired
    private DiagramRepositoryAdapter diagramRepository;

    @Autowired
    private DiagramVersionRepositoryAdapter versionRepository;

    @Autowired
    private DiagramShareRepositoryAdapter shareRepository;

    @Autowired
    private JdbcTemplate jdbc;

    @Test
    void savesAndReadsSnapshotsNewestFirst() {
        Diagram diagram = newDiagram();
        versionRepository.save(snapshot(diagram.getId(), 1));
        DiagramVersion second = versionRepository.save(snapshot(diagram.getId(), 2));

        List<DiagramVersionSummary> versions = versionRepository.findSummaries(diagram.getId(), 0, 10);

        assertThat(versions).extracting(DiagramVersionSummary::versionNumber).containsExactly(2, 1);
        assertThat(versions).first().satisfies(v -> {
            assertThat(v.id()).isEqualTo(second.id());
            assertThat(v.note()).isEqualTo("note 2");
            assertThat(v.createdBy()).isEqualTo(SEED_USER);
        });
        assertThat(versionRepository.maxVersionNumber(diagram.getId())).isEqualTo(2);
        assertThat(versionRepository.findByIdAndDiagramId(second.id(), diagram.getId()))
                .get().satisfies(v -> {
                    assertThat(v.data().json()).contains("\"n1\"");
                    assertThat(v.createdBy()).isEqualTo(SEED_USER);
                });
    }

    @Test
    void versionSummariesArePagedNewestFirstWithoutOverlap() {
        Diagram diagram = newDiagram();
        for (int i = 1; i <= 5; i++) {
            versionRepository.save(snapshot(diagram.getId(), i));
        }

        assertThat(versionRepository.findSummaries(diagram.getId(), 0, 2))
                .extracting(DiagramVersionSummary::versionNumber).containsExactly(5, 4);
        assertThat(versionRepository.findSummaries(diagram.getId(), 1, 2))
                .extracting(DiagramVersionSummary::versionNumber).containsExactly(3, 2);
        assertThat(versionRepository.findSummaries(diagram.getId(), 2, 2))
                .extracting(DiagramVersionSummary::versionNumber).containsExactly(1);
        assertThat(versionRepository.findSummaries(diagram.getId(), 3, 2)).isEmpty();
    }

    @Test
    void versionSummariesOfOtherDiagramAreNotMixedIn() {
        Diagram first = newDiagram();
        Diagram other = newDiagram();
        versionRepository.save(snapshot(first.getId(), 1));
        versionRepository.save(snapshot(other.getId(), 1));

        assertThat(versionRepository.findSummaries(first.getId(), 0, 10)).hasSize(1);
    }

    @Test
    void maxVersionNumberIsZeroWithoutSnapshots() {
        assertThat(versionRepository.maxVersionNumber(newDiagram().getId())).isZero();
    }

    @Test
    void versionIsNotFoundThroughAnotherDiagram() {
        Diagram diagram = newDiagram();
        DiagramVersion v = versionRepository.save(snapshot(diagram.getId(), 1));

        assertThat(versionRepository.findByIdAndDiagramId(v.id(), newDiagram().getId())).isEmpty();
    }

    @Test
    void duplicateVersionNumberIsConflict() {
        Diagram diagram = newDiagram();
        versionRepository.save(snapshot(diagram.getId(), 1));

        assertThatThrownBy(() -> versionRepository.save(snapshot(diagram.getId(), 1)))
                .isInstanceOf(ConflictException.class);
    }

    @Test
    void idColumnsHaveNoDatabaseDefault() {
        List<String> withDefault = jdbc.queryForList(
                "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
                        + "AND column_name = 'id' AND column_default IS NOT NULL AND table_name <> 'flyway_schema_history'",
                String.class);

        assertThat(withDefault).isEmpty();
    }

    @Test
    void insertKeepsApplicationGeneratedIdAndVersion() {
        UUID id = UUID.randomUUID();
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);

        Diagram inserted = diagramRepository.insert(
                new Diagram(id, "App id", DiagramType.UML, DATA, 1, false, SEED_USER, SEED_USER, now, now));

        assertThat(inserted.getId()).isEqualTo(id);
        assertThat(inserted.getVersion()).isEqualTo(1);
        assertThat(diagramRepository.findById(id)).get().extracting(Diagram::getTitle).isEqualTo("App id");
    }

    @Test
    void insertWithExistingIdFailsAndKeepsStoredDiagram() {
        Diagram existing = newDiagram();
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);

        assertThatThrownBy(() -> diagramRepository.insert(new Diagram(existing.getId(), "Duplicate",
                DiagramType.UML, DATA, 1, false, SEED_USER, SEED_USER, now, now)))
                .isInstanceOf(RuntimeException.class);
        assertThat(diagramRepository.findById(existing.getId())).get()
                .extracting(Diagram::getTitle).isEqualTo("Shop ERD");
    }

    @Test
    void updateWithExpectedVersionSucceeds() {
        Diagram diagram = newDiagram();
        diagram.setData(DiagramData.fromStorage("{\"nodes\": [], \"edges\": [{\"id\": \"e1\"}]}"));

        Diagram saved = diagramRepository.save(diagram);

        assertThat(saved.getVersion()).isEqualTo(2);
        Diagram stored = diagramRepository.findById(diagram.getId()).orElseThrow();
        assertThat(stored.getVersion()).isEqualTo(2);
        assertThat(stored.getData().json()).contains("\"e1\"");
    }

    @Test
    void staleUpdateIsRejectedAndRowIsUnchanged() {
        Diagram diagram = newDiagram();
        // Người khác đã lưu trước => CSDL lên version 2
        Diagram other = diagramRepository.findById(diagram.getId()).orElseThrow();
        other.setTitle("Renamed by someone else");
        diagramRepository.save(other);

        diagram.setData(DiagramData.fromStorage("{\"nodes\": [], \"edges\": []}")); // vẫn giữ version 1 đã đọc

        assertThatThrownBy(() -> diagramRepository.save(diagram))
                .isInstanceOf(OptimisticLockConflictException.class)
                .hasMessage("Diagram version conflict: requested 1, current 2");
        Diagram stored = diagramRepository.findById(diagram.getId()).orElseThrow();
        assertThat(stored.getVersion()).isEqualTo(2);
        assertThat(stored.getData().json()).contains("\"n1\"");
    }

    @Test
    void updateRoleChangesRoleOfExistingShare() {
        DiagramShare share = newShare(newDiagram().getId());

        assertThat(shareRepository.updateRole(share.getId(), share.getDiagramId(), ShareRole.EDIT)).isTrue();
        assertThat(shareRepository.findById(share.getId())).get()
                .extracting(DiagramShare::getRole).isEqualTo(ShareRole.EDIT);
    }

    @Test
    void roleUpdateAfterRevokeDoesNotRecreateTheLink() {
        DiagramShare share = newShare(newDiagram().getId());
        shareRepository.deleteById(share.getId());

        assertThat(shareRepository.updateRole(share.getId(), share.getDiagramId(), ShareRole.EDIT)).isFalse();
        assertThat(shareRepository.findByShareToken(share.getShareToken())).isEmpty();
    }

    @Test
    void roleUpdateThroughAnotherDiagramMatchesNothing() {
        DiagramShare share = newShare(newDiagram().getId());

        assertThat(shareRepository.updateRole(share.getId(), newDiagram().getId(), ShareRole.EDIT)).isFalse();
        assertThat(shareRepository.findById(share.getId())).get()
                .extracting(DiagramShare::getRole).isEqualTo(ShareRole.VIEW);
    }

    @Test
    void ownerListIsNewestFirstWithTotalAndPagesDoNotOverlap() {
        Instant base = Instant.now().truncatedTo(ChronoUnit.MICROS);
        // Hai sơ đồ cùng updatedAt: id phá hòa nên thứ tự vẫn cố định giữa các trang
        List<UUID> expected = List.of(
                diagramAt("d0", DiagramType.UML, false, base.plusSeconds(50)).getId(),
                diagramAt("d1", DiagramType.UML, false, base.plusSeconds(40)).getId(),
                diagramAt("d2", DiagramType.UML, false, base.plusSeconds(30)).getId(),
                diagramAt("d3", DiagramType.UML, false, base.plusSeconds(20)).getId(),
                diagramAt("d4", DiagramType.UML, false, base.plusSeconds(10)).getId());

        PageResult<DiagramSummary> first = diagramRepository.findByOwnerId(SEED_USER, null, "", 0, 2);
        PageResult<DiagramSummary> second = diagramRepository.findByOwnerId(SEED_USER, null, "", 1, 2);
        PageResult<DiagramSummary> third = diagramRepository.findByOwnerId(SEED_USER, null, "", 2, 2);

        assertThat(first.totalElements()).isEqualTo(5);
        assertThat(first.totalPages()).isEqualTo(3);
        assertThat(first.content()).extracting(DiagramSummary::id).containsExactly(expected.get(0), expected.get(1));
        assertThat(second.content()).extracting(DiagramSummary::id).containsExactly(expected.get(2), expected.get(3));
        assertThat(third.content()).extracting(DiagramSummary::id).containsExactly(expected.get(4));
    }

    @Test
    void ownerListEqualUpdatedAtHasStableOrderById() {
        Instant same = Instant.now().truncatedTo(ChronoUnit.MICROS);
        for (int i = 0; i < 6; i++) {
            diagramAt("same " + i, DiagramType.ERD, false, same);
        }

        List<UUID> ids = new java.util.ArrayList<>();
        for (int page = 0; page < 3; page++) {
            diagramRepository.findByOwnerId(SEED_USER, null, "", page, 2)
                    .content().forEach(d -> ids.add(d.id()));
        }

        List<UUID> inOnePage = diagramRepository.findByOwnerId(SEED_USER, null, "", 0, 6)
                .content().stream().map(DiagramSummary::id).toList();
        assertThat(ids).doesNotHaveDuplicates().hasSize(6).containsExactlyElementsOf(inOnePage);
    }

    @Test
    void ownerListFiltersByTypeAndTitleAndCountsOnlyMatches() {
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        diagramAt("Shop ERD", DiagramType.ERD, false, now);
        diagramAt("Shop UML", DiagramType.UML, false, now);
        diagramAt("Library", DiagramType.ERD, false, now);

        assertThat(diagramRepository.findByOwnerId(SEED_USER, DiagramType.ERD, "", 0, 10).totalElements())
                .isEqualTo(2);
        assertThat(diagramRepository.findByOwnerId(SEED_USER, null, "shop", 0, 10).totalElements()).isEqualTo(2);
        PageResult<DiagramSummary> both = diagramRepository.findByOwnerId(SEED_USER, DiagramType.ERD, "SHOP", 0, 10);
        assertThat(both.totalElements()).isEqualTo(1);
        assertThat(both.content()).singleElement().satisfies(d -> {
            assertThat(d.title()).isEqualTo("Shop ERD");
            assertThat(d.diagramType()).isEqualTo(DiagramType.ERD);
            assertThat(d.ownerId()).isEqualTo(SEED_USER);
            assertThat(d.version()).isEqualTo(1);
        });
    }

    @Test
    void publicListHasOnlyPublicDiagramsNewestFirstWithTotal() {
        Instant base = Instant.now().truncatedTo(ChronoUnit.MICROS);
        UUID older = diagramAt("older", DiagramType.UML, true, base.plusSeconds(1)).getId();
        UUID newer = diagramAt("newer", DiagramType.UML, true, base.plusSeconds(2)).getId();
        diagramAt("private", DiagramType.UML, false, base.plusSeconds(3));

        PageResult<DiagramSummary> result = diagramRepository.findPublicDiagrams(0, 10);

        assertThat(result.totalElements()).isEqualTo(2);
        assertThat(result.content()).extracting(DiagramSummary::id).containsExactly(newer, older);
        assertThat(result.content()).allMatch(DiagramSummary::isPublic);
    }

    @Test
    void accessInfoHasOnlyWhatPermissionChecksNeed() {
        Diagram diagram = newDiagram();

        assertThat(diagramRepository.findAccessInfo(diagram.getId())).get()
                .isEqualTo(new DiagramAccessInfo(diagram.getId(), SEED_USER, false, diagram.getVersion()));
        assertThat(diagramRepository.findAccessInfo(UUID.randomUUID())).isEmpty();
    }

    @Test
    void accessInfoReflectsPublicFlag() {
        Diagram diagram = diagramAt("open", DiagramType.UML, true, Instant.now().truncatedTo(ChronoUnit.MICROS));

        assertThat(diagramRepository.findAccessInfo(diagram.getId())).get()
                .extracting(DiagramAccessInfo::isPublic).isEqualTo(true);
    }

    private Diagram diagramAt(String title, DiagramType type, boolean isPublic, Instant updatedAt) {
        Instant created = updatedAt.minusSeconds(100);
        return diagramRepository.insert(
                new Diagram(UUID.randomUUID(), title, type, DATA, 1, isPublic, SEED_USER, SEED_USER, created, updatedAt));
    }

    private DiagramShare newShare(UUID diagramId) {
        return shareRepository.save(new DiagramShare(UUID.randomUUID(), diagramId, "token-" + UUID.randomUUID(),
                ShareRole.VIEW, Instant.now().truncatedTo(ChronoUnit.MICROS)));
    }

    private Diagram newDiagram() {
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        Diagram diagram = new Diagram(UUID.randomUUID(), "Shop ERD", DiagramType.ERD, DATA, 1, false, SEED_USER, SEED_USER, now, now);
        return diagramRepository.insert(diagram);
    }

    private DiagramVersion snapshot(UUID diagramId, int number) {
        return new DiagramVersion(UUID.randomUUID(), diagramId, number, DATA, "note " + number, SEED_USER,
                Instant.now().truncatedTo(ChronoUnit.MICROS));
    }
}
