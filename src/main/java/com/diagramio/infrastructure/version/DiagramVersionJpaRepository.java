package com.diagramio.infrastructure.version;

import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface DiagramVersionJpaRepository extends JpaRepository<DiagramVersionEntity, UUID> {

    /**
     * Projection động: {@link DiagramVersionSummaryRow} để bỏ cột {@code data};
     * {@link DiagramVersionEntity} khi tắt cờ {@code app.features.readmodel.versions} (ADR-026).
     */
    <T> List<T> findByDiagramId(UUID diagramId, Pageable pageable, Class<T> type);

    Optional<DiagramVersionEntity> findByIdAndDiagramId(UUID id, UUID diagramId);

    /** Như trên nhưng chiếu theo kiểu được truyền vào (DiagramVersionSummaryRow thì không đọc data). */
    <T> Optional<T> findByIdAndDiagramId(UUID id, UUID diagramId, Class<T> type);

    @Query("select coalesce(max(v.versionNumber), 0) from DiagramVersionEntity v where v.diagramId = :diagramId")
    int maxVersionNumber(@Param("diagramId") UUID diagramId);

    /** SELECT ... FOR UPDATE: chờ đến khi giao dịch đang giữ dòng sơ đồ commit hoặc rollback. */
    @Query(value = "select version from diagrams where id = :diagramId for update", nativeQuery = true)
    List<Integer> lockDiagramRow(@Param("diagramId") UUID diagramId);
}
