package com.diagramio.domain.diagram;

import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.DiagramAccessInfo;
import java.util.Optional;
import java.util.UUID;

public interface DiagramRepository {
    /** Thêm sơ đồ mới; id do domain cấp sẵn. Ghi trùng id sẽ báo lỗi, không ghi đè. */
    Diagram insert(Diagram diagram);

    /** Cập nhật sơ đồ đã có theo version lạc quan; đã bị sửa trước đó thì ném OptimisticLockConflictException. */
    Diagram save(Diagram diagram);

    Optional<Diagram> findById(UUID id);

    /** Chỉ id, owner và trạng thái công khai để kiểm tra quyền; không đọc data của sơ đồ. */
    Optional<DiagramAccessInfo> findAccessInfo(UUID id);

    /**
     * Một trang sơ đồ của owner kèm tổng số, mới sửa trước (updatedAt giảm dần, rồi id) nên các trang không
     * lặp hay sót dòng. Không đọc data. diagramType null = không lọc theo loại; title rỗng = không tìm theo tên.
     */
    PageResult<DiagramSummary> findByOwnerId(UUID ownerId, DiagramType diagramType, String title, int page,
                                             int size);

    /** Một trang sơ đồ công khai kèm tổng số, cùng thứ tự và cách đọc như {@link #findByOwnerId}. */
    PageResult<DiagramSummary> findPublicDiagrams(int page, int size);

    void deleteById(UUID id);
}
