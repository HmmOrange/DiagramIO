package com.diagramio.domain.version;

import com.diagramio.domain.IdGenerator;
import com.diagramio.domain.TransactionRunner;
import com.diagramio.domain.access.Caller;
import com.diagramio.domain.access.DiagramAccess;
import com.diagramio.domain.access.Permission;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.exception.InvalidInputException;
import com.diagramio.domain.exception.NotFoundException;
import com.diagramio.domain.exception.OptimisticLockConflictException;
import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/**
 * Lưu phiên bản (snapshot) và khôi phục sơ đồ về một phiên bản cũ.
 * Lưu/khôi phục khóa dòng sơ đồ trước khi đọc, nên các yêu cầu đồng thời được xếp hàng
 * và xử lý lần lượt: số thứ tự phiên bản tăng tuyến tính, snapshot luôn chụp trạng thái mới nhất.
 */
public class DiagramVersionService {

    public static final int MAX_NOTE_LENGTH = 255;
    public static final int MAX_PAGE_SIZE = 100;

    private final DiagramRepository diagramRepository;
    private final DiagramAccess access;
    private final DiagramVersionRepository versionRepository;
    private final TransactionRunner transactionRunner;
    private final Clock clock;
    private final IdGenerator ids;

    public DiagramVersionService(DiagramRepository diagramRepository,
                                 DiagramVersionRepository versionRepository,
                                 TransactionRunner transactionRunner,
                                 Clock clock,
                                 IdGenerator ids) {
        this.diagramRepository = diagramRepository;
        this.access = new DiagramAccess(diagramRepository);
        this.versionRepository = versionRepository;
        this.transactionRunner = transactionRunner;
        this.clock = clock;
        this.ids = ids;
    }

    /** Một trang lịch sử, mới nhất trước, không kèm data. Kiểm tra quyền trước rồi mới kiểm tra page/size. */
    public List<DiagramVersionSummary> listVersions(UUID diagramId, Caller caller, int page, int size) {
        access.requireAccess(diagramId, caller, Permission.VIEW_HISTORY);
        if (page < 0 || size < 1 || size > MAX_PAGE_SIZE) {
            throw new InvalidInputException(
                    "page must be non-negative and size must be between 1 and " + MAX_PAGE_SIZE);
        }
        return versionRepository.findSummaries(diagramId, page, size);
    }

    public DiagramVersion getVersion(UUID diagramId, UUID versionId, Caller caller) {
        access.requireAccess(diagramId, caller, Permission.VIEW_HISTORY);
        return findVersion(diagramId, versionId);
    }

    /**
     * expectedVersion (không bắt buộc) là version sơ đồ mà client đang thấy, ví dụ version vừa nhận
     * sau khi PUT. Nếu người khác đã sửa chen vào giữa hai lần gọi thì trả 409 thay vì chụp nhầm
     * nội dung của họ. Kiểm tra sau khi khóa dòng nên không ai chen được giữa lúc so và lúc chụp.
     */
    public DiagramVersion createVersion(UUID diagramId, String note, Integer expectedVersion, Caller caller) {
        if (note != null && note.length() > MAX_NOTE_LENGTH) {
            throw new InvalidInputException("note must not exceed " + MAX_NOTE_LENGTH + " characters");
        }
        return transactionRunner.inTransaction(() -> {
            versionRepository.lockDiagram(diagramId);
            Diagram diagram = access.require(diagramId, caller, Permission.EDIT);
            if (expectedVersion != null && !expectedVersion.equals(diagram.getVersion())) {
                throw new OptimisticLockConflictException(diagramId, expectedVersion, diagram.getVersion());
            }
            return snapshot(diagram, note, caller);
        });
    }

    /**
     * Sao lưu trạng thái hiện tại thành một snapshot, rồi chép dữ liệu của phiên bản được chọn
     * vào sơ đồ. Cả hai bước nằm trong cùng một transaction. Version của sơ đồ được tầng
     * persistence (@Version) kiểm tra và tăng lên 1, giống luồng cập nhật sơ đồ.
     */
    public RestoreResult restore(UUID diagramId, UUID versionId, Caller caller) {
        return transactionRunner.inTransaction(() -> {
            versionRepository.lockDiagram(diagramId);
            Diagram diagram = access.require(diagramId, caller, Permission.EDIT);
            DiagramVersion target = findVersion(diagramId, versionId);

            DiagramVersion backup = snapshot(diagram,
                    "Auto backup before restoring version " + target.versionNumber(), caller);

            diagram.replaceContent(target.data(), caller.userId(), Instant.now(clock));
            Diagram restored = diagramRepository.save(diagram);
            return new RestoreResult(restored, backup);
        });
    }

    private DiagramVersion snapshot(Diagram diagram, String note, Caller caller) {
        int nextNumber = versionRepository.maxVersionNumber(diagram.getId()) + 1;
        DiagramVersion version = new DiagramVersion(ids.next(), diagram.getId(), nextNumber,
                diagram.getData(), note, caller.userId(), Instant.now(clock));
        return versionRepository.save(version);
    }

    private DiagramVersion findVersion(UUID diagramId, UUID versionId) {
        return versionRepository.findByIdAndDiagramId(versionId, diagramId)
                .orElseThrow(() -> new NotFoundException("Version not found: " + versionId));
    }

}
