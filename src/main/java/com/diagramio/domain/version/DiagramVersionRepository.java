package com.diagramio.domain.version;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

/** Chỉ thêm và đọc: không có update/delete để giữ snapshot bất biến. */
public interface DiagramVersionRepository {

    /**
     * Khóa dòng sơ đồ đến hết transaction hiện tại. Các yêu cầu lưu/khôi phục phiên bản
     * của cùng một sơ đồ vì vậy xếp hàng lần lượt thay vì tranh nhau số thứ tự rồi bị 409.
     *
     * @return version hiện tại của sơ đồ (không đọc data); ném DiagramNotFoundException nếu sơ đồ không còn
     */
    int lockDiagram(UUID diagramId);

    /** Thêm snapshot mới; ném ConflictException nếu versionNumber đã tồn tại cho sơ đồ. */
    DiagramVersion save(DiagramVersion version);

    /** Một trang các snapshot của sơ đồ, mới nhất trước, không đọc data. page tính từ 0. */
    List<DiagramVersionSummary> findSummaries(UUID diagramId, int page, int size);

    Optional<DiagramVersion> findByIdAndDiagramId(UUID id, UUID diagramId);

    /** Số thứ tự snapshot lớn nhất của sơ đồ, 0 nếu chưa có. */
    int maxVersionNumber(UUID diagramId);

    /** Thông tin một snapshot của sơ đồ, không đọc data. Rỗng nếu không có hoặc thuộc sơ đồ khác. */
    Optional<DiagramVersionSummary> findSummary(UUID id, UUID diagramId);

    /**
     * Chụp dữ liệu hiện tại của sơ đồ thành snapshot mới (số thứ tự = lớn nhất + 1) và trả thông tin của nó,
     * không trả data. Gọi sau {@link #lockDiagram} để các yêu cầu xếp hàng. Ném DiagramNotFoundException
     * nếu sơ đồ không còn.
     */
    DiagramVersionSummary snapshotCurrent(UUID id, UUID diagramId, String note, UUID createdBy, Instant createdAt);

    /**
     * Chép data của snapshot vào sơ đồ, tăng version của sơ đồ 1 và ghi người/thời điểm sửa. Snapshot không đổi.
     * Gọi sau {@link #lockDiagram}. Ném NotFoundException nếu snapshot không thuộc sơ đồ này.
     */
    void copySnapshotIntoDiagram(UUID diagramId, UUID versionId, UUID changedBy, Instant changedAt);
}
