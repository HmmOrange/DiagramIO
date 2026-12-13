package com.diagramio.domain.version;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.diagramio.domain.TransactionRunner;
import com.diagramio.domain.access.Caller;
import com.diagramio.domain.access.ShareRole;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.exception.ForbiddenException;
import com.diagramio.domain.exception.InvalidInputException;
import com.diagramio.domain.exception.NotFoundException;
import com.diagramio.domain.exception.OptimisticLockConflictException;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.InOrder;

class DiagramVersionServiceTest {

    private static final Instant NOW = Instant.parse("2026-10-24T10:00:00Z");
    private static final DiagramData CURRENT_DATA = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"current\"}], \"edges\": []}");
    private static final DiagramData OLD_DATA = DiagramData.fromStorage("{\"nodes\": [{\"id\": \"old\"}], \"edges\": []}");

    private final DiagramRepository diagramRepository = mock(DiagramRepository.class);
    private final DiagramVersionRepository versionRepository = mock(DiagramVersionRepository.class);
    private final TransactionRunner inlineTransaction = new TransactionRunner() {
        @Override
        public <T> T inTransaction(java.util.function.Supplier<T> work) {
            return work.get();
        }
    };
    private static final UUID GENERATED_ID = UUID.fromString("01900000-0000-7000-8000-000000000003");
    private final DiagramVersionService service = new DiagramVersionService(diagramRepository, versionRepository,
            inlineTransaction, Clock.fixed(NOW, ZoneOffset.UTC), () -> GENERATED_ID);

    private final UUID ownerId = UUID.randomUUID();
    private final UUID diagramId = UUID.randomUUID();
    private Diagram diagram;
    private int nextNumber = 1;
    private final java.util.Map<UUID, DiagramVersion> snapshots = new java.util.HashMap<>();

    @BeforeEach
    void setUp() {
        diagram = new Diagram(diagramId, "Shop ERD", DiagramType.ERD, CURRENT_DATA, 5, false, ownerId, ownerId,
                NOW.minusSeconds(3600), NOW.minusSeconds(60));
        when(diagramRepository.findById(diagramId)).thenReturn(Optional.of(diagram));
        when(diagramRepository.findAccessInfo(diagramId)).thenAnswer(inv -> Optional.of(diagram.accessInfo()));
        when(versionRepository.lockDiagram(diagramId)).thenReturn(5);
        // Repository thật chụp dữ liệu hiện tại vào snapshot kế tiếp; ở đây giả lập: số thứ tự lấy từ nextNumber
        when(versionRepository.snapshotCurrent(any(), eq(diagramId), any(), any(), any())).thenAnswer(inv -> {
            DiagramVersion v = new DiagramVersion(inv.getArgument(0), diagramId, nextNumber, CURRENT_DATA,
                    inv.getArgument(2), inv.getArgument(3), NOW);
            snapshots.put(v.id(), v);
            return new DiagramVersionSummary(v.id(), v.versionNumber(), v.note(), v.createdBy(), NOW);
        });
        when(versionRepository.findByIdAndDiagramId(any(), eq(diagramId))).thenAnswer(inv -> {
            UUID id = inv.getArgument(0);
            return Optional.ofNullable(snapshots.get(id));
        });
        when(versionRepository.findSummary(any(), eq(diagramId))).thenAnswer(inv -> {
            DiagramVersion v = snapshots.get((UUID) inv.getArgument(0));
            return Optional.ofNullable(v).map(x -> new DiagramVersionSummary(x.id(), x.versionNumber(), x.note(),
                    x.createdBy(), x.createdAt()));
        });
    }

    // ---------- createVersion ----------

    @Test
    void ownerCreatesSnapshotOfCurrentDataWithNextNumber() {
        nextNumber = 4;

        DiagramVersion created = service.createVersion(diagramId, "Bản thiết kế ERD Pha 1", null, Caller.user(ownerId));

        assertThat(created.diagramId()).isEqualTo(diagramId);
        assertThat(created.versionNumber()).isEqualTo(4);
        assertThat(created.data()).isEqualTo(CURRENT_DATA);
        assertThat(created.note()).isEqualTo("Bản thiết kế ERD Pha 1");
        assertThat(created.createdBy()).isEqualTo(ownerId);
        assertThat(created.createdAt()).isEqualTo(NOW);
        assertThat(created.id()).isEqualTo(GENERATED_ID);
    }

    @Test
    void createAndRestoreLockTheDiagramBeforeReadingIt() {
        UUID versionId = snapshotOf(1, OLD_DATA);

        service.createVersion(diagramId, "x", null, Caller.user(ownerId));
        service.restore(diagramId, versionId, Caller.user(ownerId));

        InOrder order = inOrder(versionRepository, diagramRepository);
        order.verify(versionRepository).lockDiagram(diagramId);
        order.verify(versionRepository).snapshotCurrent(any(), eq(diagramId), any(), any(), any());
        order.verify(versionRepository).lockDiagram(diagramId);
        order.verify(versionRepository).snapshotCurrent(any(), eq(diagramId), any(), any(), any());
    }

    @Test
    void snapshotWithMatchingVersionSucceeds() {
        DiagramVersion created = service.createVersion(diagramId, "Bản của An", 5, Caller.user(ownerId));

        assertThat(created.data()).isEqualTo(CURRENT_DATA);
    }

    @Test
    void snapshotRejectsStaleVersionSoItNeverCapturesSomeoneElsesEdit() {
        // client vừa PUT xong và thấy version 4, nhưng người khác đã sửa chen vào (hiện là 5)
        assertThatThrownBy(() -> service.createVersion(diagramId, "Bản của An", 4, Caller.user(ownerId)))
                .isInstanceOf(OptimisticLockConflictException.class);
        verify(versionRepository, never()).snapshotCurrent(any(), any(), any(), any(), any());
    }

    @Test
    void firstSnapshotGetsNumberOne() {
        DiagramVersion created = service.createVersion(diagramId, null, null, Caller.user(ownerId));

        assertThat(created.versionNumber()).isEqualTo(1);
    }

    @Test
    void editShareCanCreateSnapshotWithoutUser() {
        DiagramVersion created = service.createVersion(diagramId, "edit link", null,
                Caller.shareToken(diagramId, ShareRole.EDIT));

        assertThat(created.createdBy()).isNull();
        verify(versionRepository).snapshotCurrent(any(), eq(diagramId), any(), isNull(), any());
    }

    @Test
    void viewShareCannotCreateSnapshot() {
        assertThatThrownBy(() -> service.createVersion(diagramId, "x", null, Caller.shareToken(diagramId, ShareRole.VIEW)))
                .isInstanceOf(ForbiddenException.class);
        verify(versionRepository, never()).snapshotCurrent(any(), any(), any(), any(), any());
    }

    @Test
    void strangerCannotCreateSnapshotEvenOnPublicDiagram() {
        diagram.setPublic(true);

        assertThatThrownBy(() -> service.createVersion(diagramId, "x", null, Caller.user(UUID.randomUUID())))
                .isInstanceOf(ForbiddenException.class);
        verify(versionRepository, never()).snapshotCurrent(any(), any(), any(), any(), any());
    }

    @Test
    void noteLongerThan255IsRejected() {
        String note = "a".repeat(256);

        assertThatThrownBy(() -> service.createVersion(diagramId, note, null, Caller.user(ownerId)))
                .isInstanceOf(InvalidInputException.class);
        verify(versionRepository, never()).snapshotCurrent(any(), any(), any(), any(), any());
    }

    @Test
    void createOnMissingDiagramIs404() {
        UUID missing = UUID.randomUUID();
        when(diagramRepository.findById(missing)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> service.createVersion(missing, "x", null, Caller.user(ownerId)))
                .isInstanceOf(NotFoundException.class);
    }

    // ---------- list / get ----------

    @Test
    void viewerCanListVersions() {
        DiagramVersionSummary v = new DiagramVersionSummary(UUID.randomUUID(), 1, "note", ownerId, NOW);
        when(versionRepository.findSummaries(diagramId, 0, 50)).thenReturn(List.of(v));

        assertThat(service.listVersions(diagramId, Caller.shareToken(diagramId, ShareRole.VIEW), 0, 50))
                .containsExactly(v);
        // chỉ cần biết quyền nên không đọc cả sơ đồ (kèm data)
        verify(diagramRepository, never()).findById(diagramId);
    }

    @Test
    void listVersionsPassesPageAndSizeToTheRepository() {
        when(versionRepository.findSummaries(diagramId, 2, 10)).thenReturn(List.of());

        assertThat(service.listVersions(diagramId, Caller.user(ownerId), 2, 10)).isEmpty();
        verify(versionRepository).findSummaries(diagramId, 2, 10);
    }

    @Test
    void listVersionsRejectsInvalidPageOrSizeWithoutReadingHistory() {
        Caller owner = Caller.user(ownerId);

        assertThatThrownBy(() -> service.listVersions(diagramId, owner, -1, 50))
                .isInstanceOf(InvalidInputException.class);
        assertThatThrownBy(() -> service.listVersions(diagramId, owner, 0, 0))
                .isInstanceOf(InvalidInputException.class);
        assertThatThrownBy(() -> service.listVersions(diagramId, owner, 0, DiagramVersionService.MAX_PAGE_SIZE + 1))
                .isInstanceOf(InvalidInputException.class);
        verify(versionRepository, never()).findSummaries(any(), anyInt(), anyInt());
    }

    @Test
    void listVersionsMaxPageSizeIsAccepted() {
        service.listVersions(diagramId, Caller.user(ownerId), 0, DiagramVersionService.MAX_PAGE_SIZE);

        verify(versionRepository).findSummaries(diagramId, 0, DiagramVersionService.MAX_PAGE_SIZE);
    }

    @Test
    void strangerIsDeniedBeforePageValidation() {
        // quyền được kiểm tra trước: người không có quyền luôn nhận 403, không biết page/size có hợp lệ không
        assertThatThrownBy(() -> service.listVersions(diagramId, Caller.user(UUID.randomUUID()), -1, 0))
                .isInstanceOf(ForbiddenException.class);
    }

    @Test
    void strangerCannotListVersionsOfPublicDiagram() {
        diagram.setPublic(true);

        assertThatThrownBy(() -> service.listVersions(diagramId, Caller.user(UUID.randomUUID()), 0, 50))
                .isInstanceOf(ForbiddenException.class);
    }

    @Test
    void getVersionReturnsSnapshot() {
        UUID versionId = UUID.randomUUID();
        DiagramVersion v = version(versionId, 2, OLD_DATA);
        when(versionRepository.findByIdAndDiagramId(versionId, diagramId)).thenReturn(Optional.of(v));

        assertThat(service.getVersion(diagramId, versionId, Caller.user(ownerId))).isEqualTo(v);
    }

    @Test
    void versionOfAnotherDiagramIs404() {
        UUID versionId = UUID.randomUUID();
        when(versionRepository.findByIdAndDiagramId(versionId, diagramId)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> service.getVersion(diagramId, versionId, Caller.user(ownerId)))
                .isInstanceOf(NotFoundException.class);
    }

    // ---------- restore ----------

    private UUID snapshotOf(int number, DiagramData data) {
        DiagramVersion v = version(UUID.randomUUID(), number, data);
        snapshots.put(v.id(), v);
        return v.id();
    }

    @Test
    void restoreBacksUpCurrentStateThenCopiesSnapshotIntoDiagram() {
        UUID versionId = snapshotOf(2, OLD_DATA);
        nextNumber = 8;

        RestoreResult result = service.restore(diagramId, versionId, Caller.user(ownerId));

        InOrder order = inOrder(versionRepository, diagramRepository);
        order.verify(versionRepository).lockDiagram(diagramId);
        order.verify(versionRepository).snapshotCurrent(GENERATED_ID, diagramId, "Auto backup before restoring version 2",
                ownerId, NOW);
        order.verify(versionRepository).copySnapshotIntoDiagram(diagramId, versionId, ownerId, NOW);
        order.verify(diagramRepository).findById(diagramId);
        assertThat(result.backup().versionNumber()).isEqualTo(8);
        assertThat(result.backup().note()).isEqualTo("Auto backup before restoring version 2");
        assertThat(result.diagram()).isSameAs(diagram);
    }

    @Test
    void strangerIsDeniedBeforeTheTransactionAndTheRowLock() {
        UUID versionId = UUID.randomUUID();

        assertThatThrownBy(() -> service.restore(diagramId, versionId, Caller.user(UUID.randomUUID())))
                .isInstanceOf(ForbiddenException.class);
        assertThatThrownBy(() -> service.createVersion(diagramId, "x", null, Caller.user(UUID.randomUUID())))
                .isInstanceOf(ForbiddenException.class);
        verify(versionRepository, never()).lockDiagram(any());
    }

    @Test
    void permissionIsCheckedAgainAfterTheLockForCreateAndRestore() {
        UUID versionId = snapshotOf(1, OLD_DATA);

        service.createVersion(diagramId, "x", null, Caller.user(ownerId));
        service.restore(diagramId, versionId, Caller.user(ownerId));

        // mỗi thao tác kiểm quyền hai lần: trước transaction và sau khi khóa
        verify(diagramRepository, org.mockito.Mockito.times(4)).findAccessInfo(diagramId);
    }

    @Test
    void editShareCanRestore() {
        UUID versionId = snapshotOf(1, OLD_DATA);

        service.restore(diagramId, versionId, Caller.shareToken(diagramId, ShareRole.EDIT));

        verify(versionRepository).copySnapshotIntoDiagram(diagramId, versionId, null, NOW);
    }

    @Test
    void viewerCannotRestoreAndNothingIsWritten() {
        UUID versionId = snapshotOf(1, OLD_DATA);

        assertThatThrownBy(() -> service.restore(diagramId, versionId, Caller.shareToken(diagramId, ShareRole.VIEW)))
                .isInstanceOf(ForbiddenException.class);
        verify(versionRepository, never()).snapshotCurrent(any(), any(), any(), any(), any());
        verify(versionRepository, never()).copySnapshotIntoDiagram(any(), any(), any(), any());
    }

    @Test
    void restoringMissingVersionIs404AndNothingIsWritten() {
        UUID versionId = UUID.randomUUID();

        assertThatThrownBy(() -> service.restore(diagramId, versionId, Caller.user(ownerId)))
                .isInstanceOf(NotFoundException.class);
        verify(versionRepository, never()).snapshotCurrent(any(), any(), any(), any(), any());
        verify(versionRepository, never()).copySnapshotIntoDiagram(any(), any(), any(), any());
    }

    private DiagramVersion version(UUID id, int number, DiagramData data) {
        return new DiagramVersion(id, diagramId, number, data, "note " + number, ownerId, NOW.minusSeconds(600));
    }
}
