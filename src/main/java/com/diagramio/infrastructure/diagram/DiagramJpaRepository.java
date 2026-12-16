package com.diagramio.infrastructure.diagram;

import java.util.Optional;
import java.util.UUID;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

public interface DiagramJpaRepository extends JpaRepository<DiagramEntity, UUID> {

    /** Chỉ SELECT id, owner_id, is_public, version để kiểm tra quyền, không đọc cột data. */
    Optional<DiagramAccessRow> findAccessById(UUID id);

    // Projection động: truyền DiagramSummaryRow.class để chỉ SELECT cột tóm tắt (không đọc data);
    // truyền DiagramEntity.class khi tắt cờ app.features.readmodel.list để đọc như upstream (ADR-026).

    <T> Page<T> findByOwnerId(UUID ownerId, Pageable pageable, Class<T> type);

    <T> Page<T> findByOwnerIdAndDiagramType(
            UUID ownerId, String diagramType, Pageable pageable, Class<T> type);

    <T> Page<T> findByOwnerIdAndTitleContainingIgnoreCase(
            UUID ownerId, String title, Pageable pageable, Class<T> type);

    <T> Page<T> findByOwnerIdAndDiagramTypeAndTitleContainingIgnoreCase(
            UUID ownerId, String diagramType, String title, Pageable pageable, Class<T> type);

    <T> Page<T> findByIsPublicTrue(Pageable pageable, Class<T> type);
}
