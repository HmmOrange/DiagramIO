package com.diagramio.infrastructure.diagram;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.diagramio.config.DiagramConfig;
import com.diagramio.domain.IdGenerator;
import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.DiagramAccessInfo;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramSummary;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.infrastructure.ReadModelProperties;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.data.domain.PageImpl;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.data.domain.Sort;

/** Cờ app.features.readmodel.access và .list (ADR-026): bật thì đọc projection, tắt thì nạp cả entity như upstream. */
class DiagramRepositoryAdapterReadModelTest {

    private static final UUID ID = UUID.randomUUID();
    private static final UUID OWNER = UUID.randomUUID();
    private static final Instant CREATED = Instant.parse("2026-12-01T10:00:00Z");
    private static final Instant UPDATED = Instant.parse("2026-12-02T10:00:00Z");

    private final DiagramJpaRepository repository = mock(DiagramJpaRepository.class);
    private final DiagramMapper mapper = new DiagramMapper();

    @Test
    void accessOnReadsProjectionOnly() {
        when(repository.findAccessById(ID)).thenReturn(Optional.of(new DiagramAccessRow(ID, OWNER, true, 3)));

        Optional<DiagramAccessInfo> info = adapter(ReadModelProperties.allOn()).findAccessInfo(ID);

        assertThat(info).contains(new DiagramAccessInfo(ID, OWNER, true, 3));
        verify(repository, never()).findById(any());
    }

    @Test
    void accessOffLoadsWholeDiagramAndGivesSameAnswer() {
        when(repository.findById(ID)).thenReturn(Optional.of(entity()));

        Optional<DiagramAccessInfo> info = adapter(ReadModelProperties.allOff()).findAccessInfo(ID);

        assertThat(info).contains(new DiagramAccessInfo(ID, OWNER, true, 3));
        verify(repository, never()).findAccessById(any());
    }

    @Test
    void accessOffMissingDiagramIsEmpty() {
        when(repository.findById(ID)).thenReturn(Optional.empty());

        assertThat(adapter(ReadModelProperties.allOff()).findAccessInfo(ID)).isEmpty();
    }

    @Test
    void ownerListOnAndOffReturnTheSamePage() {
        when(repository.findByOwnerId(eq(OWNER), any(), eq(DiagramSummaryRow.class)))
                .thenAnswer(call -> new PageImpl<>(List.of(row()), call.getArgument(1, Pageable.class), 7));
        when(repository.findByOwnerId(eq(OWNER), any(), eq(DiagramEntity.class)))
                .thenAnswer(call -> new PageImpl<>(List.of(entity()), call.getArgument(1, Pageable.class), 7));

        // Trang cỡ 1 để dữ liệu giả hợp lệ: PageImpl tự sửa tổng khi trang đầu chưa đầy
        PageResult<DiagramSummary> on = adapter(ReadModelProperties.allOn()).findByOwnerId(OWNER, null, null, 0, 1);
        PageResult<DiagramSummary> off = adapter(ReadModelProperties.allOff()).findByOwnerId(OWNER, null, null, 0, 1);

        assertThat(off).isEqualTo(on);
        assertThat(off.totalElements()).isEqualTo(7);
        assertThat(off.content()).containsExactly(summary());
    }

    @Test
    void ownerListOffUsesUpstreamQueriesPagePlusSeparateCount() {
        when(repository.findByOwnerId(eq(OWNER), any(), eq(DiagramEntity.class)))
                .thenAnswer(call -> new PageImpl<>(List.of(entity()), call.getArgument(1, Pageable.class), 1));

        adapter(ReadModelProperties.allOff()).findByOwnerId(OWNER, null, null, 2, 20);

        verify(repository).findByOwnerId(OWNER,
                PageRequest.of(2, 20, Sort.by(Sort.Order.desc("updatedAt"), Sort.Order.asc("id"))),
                DiagramEntity.class);
        verify(repository).findByOwnerId(OWNER, PageRequest.of(0, 1), DiagramEntity.class);
        verify(repository, never()).findByOwnerId(any(), any(), eq(DiagramSummaryRow.class));
    }

    @Test
    void ownerListOffKeepsTypeAndTitleFilters() {
        when(repository.findByOwnerIdAndDiagramTypeAndTitleContainingIgnoreCase(
                eq(OWNER), eq("ERD"), eq("shop"), any(), eq(DiagramEntity.class)))
                .thenAnswer(call -> new PageImpl<>(List.of(entity()), call.getArgument(3, Pageable.class), 1));

        PageResult<DiagramSummary> off = adapter(ReadModelProperties.allOff())
                .findByOwnerId(OWNER, DiagramType.ERD, "shop", 0, 20);

        assertThat(off.content()).containsExactly(summary());
        verify(repository, times(2)).findByOwnerIdAndDiagramTypeAndTitleContainingIgnoreCase(
                eq(OWNER), eq("ERD"), eq("shop"), any(), eq(DiagramEntity.class));
        verify(repository, never()).findByOwnerId(any(), any(), any());
        verify(repository, never()).findByOwnerIdAndDiagramTypeAndTitleContainingIgnoreCase(any(), anyString(),
                anyString(), any(), eq(DiagramSummaryRow.class));
    }

    @Test
    void publicListOnAndOffReturnTheSamePage() {
        when(repository.findByIsPublicTrue(any(), eq(DiagramSummaryRow.class)))
                .thenAnswer(call -> new PageImpl<>(List.of(row()), call.getArgument(0, Pageable.class), 3));
        when(repository.findByIsPublicTrue(any(), eq(DiagramEntity.class)))
                .thenAnswer(call -> new PageImpl<>(List.of(entity()), call.getArgument(0, Pageable.class), 3));

        PageResult<DiagramSummary> on = adapter(ReadModelProperties.allOn()).findPublicDiagrams(0, 1);
        PageResult<DiagramSummary> off = adapter(ReadModelProperties.allOff()).findPublicDiagrams(0, 1);

        assertThat(off).isEqualTo(on);
        verify(repository, times(2)).findByIsPublicTrue(any(), eq(DiagramEntity.class));
    }

    @Test
    void listFlagDoesNotAffectAccessCheckAndViceVersa() {
        when(repository.findAccessById(ID)).thenReturn(Optional.of(new DiagramAccessRow(ID, OWNER, true, 3)));
        when(repository.findByIsPublicTrue(any(), eq(DiagramEntity.class)))
                .thenAnswer(call -> new PageImpl<>(List.of(entity()), call.getArgument(0, Pageable.class), 1));
        DiagramRepositoryAdapter onlyListOff = adapter(new ReadModelProperties(true, false, true));

        onlyListOff.findAccessInfo(ID);
        onlyListOff.findPublicDiagrams(0, 20);

        verify(repository).findAccessById(ID);
        verify(repository, never()).findById(any());
        verify(repository, never()).findByIsPublicTrue(any(), eq(DiagramSummaryRow.class));
    }

    @Test
    void readModelPropertiesBindThroughDiagramConfig() {
        new ApplicationContextRunner()
                .withUserConfiguration(DiagramConfig.class)
                .withBean(DiagramRepository.class, () -> mock(DiagramRepository.class))
                .withBean(IdGenerator.class, () -> mock(IdGenerator.class))
                .withPropertyValues("app.features.readmodel.list=false")
                .run(ctx -> {
                    ReadModelProperties props = ctx.getBean(ReadModelProperties.class);
                    assertThat(props).isEqualTo(new ReadModelProperties(true, false, true));
                });
    }

    private DiagramRepositoryAdapter adapter(ReadModelProperties readModel) {
        return new DiagramRepositoryAdapter(repository, mapper, readModel);
    }

    private static DiagramEntity entity() {
        DiagramEntity entity = new DiagramEntity();
        entity.setId(ID);
        entity.setTitle("Shop ERD");
        entity.setDiagramType("ERD");
        entity.setData("{\"nodes\": [{\"id\": \"n1\"}], \"edges\": []}");
        entity.setVersion(3);
        entity.setPublic(true);
        entity.setOwnerId(OWNER);
        entity.setUpdatedBy(OWNER);
        entity.setCreatedAt(CREATED);
        entity.setUpdatedAt(UPDATED);
        return entity;
    }

    private static DiagramSummaryRow row() {
        return new DiagramSummaryRow(ID, "Shop ERD", "ERD", 3, true, OWNER, OWNER, CREATED, UPDATED);
    }

    private static DiagramSummary summary() {
        return new DiagramSummary(ID, "Shop ERD", DiagramType.ERD, 3, true, OWNER, OWNER, CREATED, UPDATED);
    }
}
