package com.diagramio.infrastructure.version;

import com.diagramio.domain.exception.ConflictException;
import com.diagramio.domain.version.DiagramVersion;
import com.diagramio.domain.version.DiagramVersionRepository;
import com.diagramio.domain.version.DiagramVersionSummary;
import com.diagramio.infrastructure.ReadModelProperties;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceException;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import org.hibernate.exception.ConstraintViolationException;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Repository;

@Repository
public class DiagramVersionRepositoryAdapter implements DiagramVersionRepository {

    private final DiagramVersionJpaRepository jpaRepository;
    private final EntityManager entityManager;
    private final ReadModelProperties readModel;

    public DiagramVersionRepositoryAdapter(DiagramVersionJpaRepository jpaRepository, EntityManager entityManager,
                                           ReadModelProperties readModel) {
        this.jpaRepository = jpaRepository;
        this.entityManager = entityManager;
        this.readModel = Objects.requireNonNull(readModel, "readModel");
    }

    @Override
    public void lockDiagram(UUID diagramId) {
        jpaRepository.lockDiagramRow(diagramId);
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
