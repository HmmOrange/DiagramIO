package com.diagramio.infrastructure.version;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.version.DiagramVersion;
import com.diagramio.domain.version.DiagramVersionSummary;
import com.diagramio.infrastructure.DataFeatureProperties;
import com.diagramio.infrastructure.ReadModelProperties;
import jakarta.persistence.EntityManager;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;

/** Cờ app.features.readmodel.versions (ADR-026): bật thì đọc projection, tắt thì nạp snapshot kèm data như upstream. */
class DiagramVersionRepositoryAdapterReadModelTest {

    private static final UUID DIAGRAM = UUID.randomUUID();
    private static final UUID USER = UUID.randomUUID();
    private static final Instant AT = Instant.parse("2026-12-01T10:00:00Z");
    private static final PageRequest SECOND_PAGE_NEWEST_FIRST =
            PageRequest.of(1, 2, Sort.by(Sort.Direction.DESC, "versionNumber"));

    private final DiagramVersionJpaRepository repository = mock(DiagramVersionJpaRepository.class);

    @Test
    void onAndOffReturnTheSameSummariesForTheSamePage() {
        when(repository.findByDiagramId(DIAGRAM, SECOND_PAGE_NEWEST_FIRST, DiagramVersionSummaryRow.class))
                .thenReturn(List.of(
                        new DiagramVersionSummaryRow(versionId(2), 2, "note 2", USER, AT),
                        new DiagramVersionSummaryRow(versionId(1), 1, "note 1", USER, AT)));
        when(repository.findByDiagramId(DIAGRAM, SECOND_PAGE_NEWEST_FIRST, DiagramVersionEntity.class))
                .thenReturn(List.of(
                        DiagramVersionEntity.fromDomain(version(2)), DiagramVersionEntity.fromDomain(version(1))));

        List<DiagramVersionSummary> on = adapter(ReadModelProperties.allOn()).findSummaries(DIAGRAM, 1, 2);
        List<DiagramVersionSummary> off = adapter(ReadModelProperties.allOff()).findSummaries(DIAGRAM, 1, 2);

        assertThat(off).isEqualTo(on);
        assertThat(off).extracting(DiagramVersionSummary::versionNumber).containsExactly(2, 1);
    }

    @Test
    void onNeverLoadsSnapshotData() {
        adapter(ReadModelProperties.allOn()).findSummaries(DIAGRAM, 0, 50);

        verify(repository).findByDiagramId(eq(DIAGRAM), any(), eq(DiagramVersionSummaryRow.class));
        verify(repository, never()).findByDiagramId(any(), any(), eq(DiagramVersionEntity.class));
    }

    @Test
    void offLoadsWholeSnapshotsButKeepsPaging() {
        adapter(ReadModelProperties.allOff()).findSummaries(DIAGRAM, 1, 2);

        verify(repository).findByDiagramId(DIAGRAM, SECOND_PAGE_NEWEST_FIRST, DiagramVersionEntity.class);
        verify(repository, never()).findByDiagramId(any(), any(), eq(DiagramVersionSummaryRow.class));
    }

    private DiagramVersionRepositoryAdapter adapter(ReadModelProperties readModel) {
        return new DiagramVersionRepositoryAdapter(repository, mock(EntityManager.class), readModel,
                new DataFeatureProperties(false));
    }

    private static DiagramVersion version(int number) {
        return new DiagramVersion(versionId(number), DIAGRAM, number,
                DiagramData.fromStorage("{\"nodes\": [], \"edges\": []}"), "note " + number, USER, AT);
    }

    private static UUID versionId(int number) {
        return new UUID(0, number);
    }
}
