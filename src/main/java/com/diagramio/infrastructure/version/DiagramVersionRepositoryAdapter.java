package com.diagramio.infrastructure.version;

import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.exception.ConflictException;
import com.diagramio.domain.exception.DiagramNotFoundException;
import com.diagramio.domain.exception.NotFoundException;
import com.diagramio.domain.version.DiagramVersion;
import com.diagramio.domain.version.DiagramVersionRepository;
import com.diagramio.domain.version.DiagramVersionSummary;
import com.diagramio.infrastructure.DataFeatureProperties;
import com.diagramio.infrastructure.ReadModelProperties;
import com.diagramio.infrastructure.diagram.DiagramEntity;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceException;
import java.time.Instant;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import org.hibernate.exception.ConstraintViolationException;
import org.hibernate.query.NativeQuery;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Repository;

@Repository
public class DiagramVersionRepositoryAdapter implements DiagramVersionRepository {

    private final DiagramVersionJpaRepository jpaRepository;
    private final EntityManager entityManager;
    private final ReadModelProperties readModel;
    private final DataFeatureProperties dataFeatures;

    public DiagramVersionRepositoryAdapter(DiagramVersionJpaRepository jpaRepository, EntityManager entityManager,
                                           ReadModelProperties readModel, DataFeatureProperties dataFeatures) {
        this.jpaRepository = jpaRepository;
        this.entityManager = entityManager;
        this.readModel = Objects.requireNonNull(readModel, "readModel");
        this.dataFeatures = Objects.requireNonNull(dataFeatures, "dataFeatures");
    }

    @Override
    public int lockDiagram(UUID diagramId) {
        return jpaRepository.lockDiagramRow(diagramId).stream().findFirst()
                .orElseThrow(() -> new DiagramNotFoundException("Diagram not found: " + diagramId));
    }

    @Override
    public Optional<DiagramVersionSummary> findSummary(UUID id, UUID diagramId) {
        return jpaRepository.findByIdAndDiagramId(id, diagramId, DiagramVersionSummaryRow.class)
                .map(DiagramVersionRepositoryAdapter::toSummary);
    }

    @Override
    public DiagramVersionSummary snapshotCurrent(UUID id, UUID diagramId, String note, UUID createdBy, Instant createdAt) {
        if (dataFeatures.snapshotDbCopy()) {
            return snapshotInDatabase(id, diagramId, note, createdBy, createdAt);
        }

        // Cờ tắt: đọc data vào app rồi ghi lại như trước
        DiagramEntity diagram = entityManager.find(DiagramEntity.class, diagramId);
        if (diagram == null) {
            throw new DiagramNotFoundException("Diagram not found: " + diagramId);
        }
        DiagramVersion saved = save(new DiagramVersion(id, diagramId,
                jpaRepository.maxVersionNumber(diagramId) + 1, DiagramData.fromStorage(diagram.getData()), note,
                createdBy, createdAt));
        return new DiagramVersionSummary(saved.id(), saved.versionNumber(), saved.note(), saved.createdBy(),
                saved.createdAt());
    }

    @Override
    public void copySnapshotIntoDiagram(UUID diagramId, UUID versionId, UUID changedBy, Instant changedAt) {
        if (dataFeatures.snapshotDbCopy()) {
            copyInDatabase(diagramId, versionId, changedBy, changedAt);
            return;
        }
        DiagramVersionEntity snapshot = jpaRepository.findByIdAndDiagramId(versionId, diagramId)
                .orElseThrow(() -> new NotFoundException("Version not found: " + versionId));
        DiagramEntity diagram = entityManager.find(DiagramEntity.class, diagramId);
        if (diagram == null) {
            throw new DiagramNotFoundException("Diagram not found: " + diagramId);
        }
        diagram.setData(snapshot.data());
        diagram.setUpdatedBy(changedBy);
        diagram.setUpdatedAt(changedAt);
        entityManager.flush(); // @Version kiểm tra và tăng version của sơ đồ lên 1
    }

    /** INSERT ... SELECT: data đi từ diagrams sang diagram_versions mà không qua JVM. Số thứ tự an toàn nhờ khóa dòng. */
    private DiagramVersionSummary snapshotInDatabase(UUID id, UUID diagramId, String note, UUID createdBy, Instant createdAt) {
        entityManager.flush();
        List<?> rows = nativeQuery("""
                        insert into diagram_versions (id, diagram_id, version_number, data, note, created_by, created_at)
                        select cast(:id as uuid), d.id,
                               (select coalesce(max(v.version_number), 0) + 1 from diagram_versions v where v.diagram_id = d.id),
                               d.data, :note, :createdBy, :createdAt
                        from diagrams d where d.id = :diagramId
                        returning id, version_number
                        """)
                .setParameter("id", id, UUID.class)
                .setParameter("note", note, String.class)
                .setParameter("createdBy", createdBy, UUID.class)
                .setParameter("createdAt", createdAt, Instant.class)
                .setParameter("diagramId", diagramId, UUID.class)
                .getResultList();
        if (rows.size() != 1) {
            throw new DiagramNotFoundException("Diagram not found: " + diagramId);
        }
        Object[] row = (Object[]) rows.get(0);
        return new DiagramVersionSummary((UUID) row[0], ((Number) row[1]).intValue(), note, createdBy, createdAt);
    }

    /** UPDATE ... FROM: chép data của snapshot vào sơ đồ trong DB. Xóa persistence context để không giữ data cũ. */
    private void copyInDatabase(UUID diagramId, UUID versionId, UUID changedBy, Instant changedAt) {
        entityManager.flush();
        int updated = nativeQuery("""
                        update diagrams d
                        set data = v.data, version = d.version + 1, updated_by = :changedBy, updated_at = :changedAt
                        from diagram_versions v
                        where d.id = :diagramId and v.id = :versionId and v.diagram_id = d.id
                        """)
                .setParameter("changedBy", changedBy, UUID.class)
                .setParameter("changedAt", changedAt, Instant.class)
                .setParameter("diagramId", diagramId, UUID.class)
                .setParameter("versionId", versionId, UUID.class)
                .executeUpdate();
        entityManager.clear();
        if (updated != 1) {
            throw new NotFoundException("Version not found: " + versionId);
        }
    }

    /** Hibernate NativeQuery: setParameter(tên, giá trị, kiểu) bind đúng kiểu cả khi giá trị null (note, createdBy). */
    private NativeQuery<?> nativeQuery(String sql) {
        return entityManager.createNativeQuery(sql).unwrap(NativeQuery.class);
    }

    private static DiagramVersionSummary toSummary(DiagramVersionSummaryRow row) {
        return new DiagramVersionSummary(row.id(), row.versionNumber(), row.note(), row.createdBy(), row.createdAt());
    }

    @Override
    public DiagramVersion save(DiagramVersion version) {
        // persist (không phải merge): snapshot chỉ được thêm mới, không bao giờ ghi đè
        DiagramVersionEntity entity = DiagramVersionEntity.fromDomain(version);
        try {
            entityManager.persist(entity);
            entityManager.flush();
        } catch (PersistenceException ex) {
            // Lưới an toàn: bình thường lockDiagram đã xếp hàng các yêu cầu nên không trùng số thứ tự
            if (ex instanceof ConstraintViolationException || ex.getCause() instanceof ConstraintViolationException) {
                throw new ConflictException("Another version was saved at the same time, please retry");
            }
            throw ex;
        }
        return entity.toDomain();
    }

    @Override
    public List<DiagramVersionSummary> findSummaries(UUID diagramId, int page, int size) {
        Pageable newestFirst = PageRequest.of(page, size, Sort.by(Sort.Direction.DESC, "versionNumber"));
        if (!readModel.versions()) {
            // Cờ tắt (ADR-026): như upstream, nạp snapshot kèm data rồi bỏ data. Vẫn giữ phân trang vì đó là hợp đồng API.
            return jpaRepository.findByDiagramId(diagramId, newestFirst, DiagramVersionEntity.class).stream()
                    .map(DiagramVersionEntity::toDomain)
                    .map(v -> new DiagramVersionSummary(v.id(), v.versionNumber(), v.note(), v.createdBy(),
                            v.createdAt()))
                    .toList();
        }
        return jpaRepository.findByDiagramId(diagramId, newestFirst, DiagramVersionSummaryRow.class).stream()
                .map(row -> new DiagramVersionSummary(row.id(), row.versionNumber(), row.note(), row.createdBy(),
                        row.createdAt()))
                .toList();
    }

    @Override
    public Optional<DiagramVersion> findByIdAndDiagramId(UUID id, UUID diagramId) {
        return jpaRepository.findByIdAndDiagramId(id, diagramId).map(DiagramVersionEntity::toDomain);
    }

    @Override
    public int maxVersionNumber(UUID diagramId) {
        return jpaRepository.maxVersionNumber(diagramId);
    }
}
