package com.diagramio.domain.diagram;

import com.diagramio.domain.PageResult;
import java.util.Optional;
import java.util.UUID;

public interface DiagramRepository {
    Diagram save(Diagram diagram);

    Optional<Diagram> findById(UUID id);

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
