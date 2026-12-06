package com.diagramio.infrastructure.diagram;

import java.util.Optional;
import java.util.UUID;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

public interface DiagramJpaRepository extends JpaRepository<DiagramEntity, UUID> {

    /** Chỉ SELECT id, owner_id, is_public để kiểm tra quyền, không đọc cột data. */
    Optional<DiagramAccessRow> findAccessById(UUID id);

    // Các truy vấn danh sách trả DiagramSummaryRow nên chỉ SELECT cột tóm tắt, không đọc cột data (JSONB lớn).

    Page<DiagramSummaryRow> findByOwnerId(UUID ownerId, Pageable pageable);

    Page<DiagramSummaryRow> findByOwnerIdAndDiagramType(
            UUID ownerId, String diagramType, Pageable pageable);

    Page<DiagramSummaryRow> findByOwnerIdAndTitleContainingIgnoreCase(
            UUID ownerId, String title, Pageable pageable);

    Page<DiagramSummaryRow> findByOwnerIdAndDiagramTypeAndTitleContainingIgnoreCase(
            UUID ownerId, String diagramType, String title,
            Pageable pageable);

    Page<DiagramSummaryRow> findByIsPublicTrue(Pageable pageable);
}
