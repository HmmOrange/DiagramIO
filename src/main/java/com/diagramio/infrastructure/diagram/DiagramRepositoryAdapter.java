package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.DiagramAccessInfo;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramSummary;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.exception.OptimisticLockConflictException;
import com.diagramio.infrastructure.ReadModelProperties;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import org.springframework.dao.OptimisticLockingFailureException;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Repository;

@Repository
public class DiagramRepositoryAdapter implements DiagramRepository {

    private final DiagramJpaRepository repository;
    private final DiagramMapper mapper;
    private final ReadModelProperties readModel;

    public DiagramRepositoryAdapter(DiagramJpaRepository repository, DiagramMapper mapper,
                                    ReadModelProperties readModel) {
        this.repository = repository;
        this.mapper = mapper;
        this.readModel = Objects.requireNonNull(readModel, "readModel");
    }

    @Override
    public Diagram insert(Diagram diagram) {
        DiagramEntity entity = mapper.toEntity(diagram);
        entity.markNew();
        return mapper.toDomain(repository.saveAndFlush(entity));
    }

    /**
     * Ghi ngay (saveAndFlush) để @Version kiểm tra và tăng version trong cùng lời gọi:
     * nếu người khác vừa ghi trước thì trả về 409 thay vì lỗi lúc commit.
     */
    @Override
    public Diagram save(Diagram diagram) {
        try {
            return mapper.toDomain(repository.saveAndFlush(mapper.toEntity(diagram)));
        } catch (OptimisticLockingFailureException ex) {
            Integer currentVersion = repository.findById(diagram.getId()).map(DiagramEntity::getVersion).orElse(null);
            throw new OptimisticLockConflictException(diagram.getId(), diagram.getVersion(), currentVersion);
        }
    }

    @Override
    public Optional<Diagram> findById(UUID id) {
        return repository.findById(id).map(mapper::toDomain);
    }

    @Override
    public Optional<DiagramAccessInfo> findAccessInfo(UUID id) {
        if (!readModel.access()) {
            // Cờ tắt (ADR-026): đọc như upstream, nạp cả sơ đồ kèm data chỉ để lấy owner và isPublic
            return repository.findById(id).map(mapper::toDomain).map(Diagram::accessInfo);
        }
        return repository.findAccessById(id)
                .map(row -> new DiagramAccessInfo(row.id(), row.ownerId(), row.isPublic(), row.version()));
    }

    @Override
    public PageResult<DiagramSummary> findByOwnerId(UUID ownerId, DiagramType diagramType, String title,
                                                    int page, int size) {
        if (!readModel.list()) {
            // Cờ tắt (ADR-026): như upstream, nạp trang kèm data rồi đếm bằng một lượt truy vấn trang riêng
            Page<DiagramEntity> entities = findPage(ownerId, diagramType, title, newestFirst(page, size),
                    DiagramEntity.class);
            long total = findPage(ownerId, diagramType, title, PageRequest.of(0, 1), DiagramEntity.class)
                    .getTotalElements();
            return toFullResult(entities, total, page, size);
        }
        return toResult(findPage(ownerId, diagramType, title, newestFirst(page, size), DiagramSummaryRow.class),
                page, size);
    }

    @Override
    public PageResult<DiagramSummary> findPublicDiagrams(int page, int size) {
        if (!readModel.list()) {
            Page<DiagramEntity> entities = repository.findByIsPublicTrue(newestFirst(page, size), DiagramEntity.class);
            long total = repository.findByIsPublicTrue(PageRequest.of(0, 1), DiagramEntity.class).getTotalElements();
            return toFullResult(entities, total, page, size);
        }
        return toResult(repository.findByIsPublicTrue(newestFirst(page, size), DiagramSummaryRow.class), page, size);
    }

    @Override
    public void deleteById(UUID id) {
        repository.deleteById(id);
    }

    /** Có sắp xếp cố định (id phá hòa) nên các trang liên tiếp không lặp hay sót dòng. */
    private static PageRequest newestFirst(int page, int size) {
        return PageRequest.of(page, size, Sort.by(Sort.Order.desc("updatedAt"), Sort.Order.asc("id")));
    }

    private PageResult<DiagramSummary> toResult(Page<DiagramSummaryRow> result, int page, int size) {
        return new PageResult<>(result.getContent().stream().map(mapper::toSummary).toList(), page, size,
                result.getTotalElements());
    }

    private <T> Page<T> findPage(
            UUID ownerId, DiagramType diagramType, String title, PageRequest pageRequest, Class<T> type) {
        boolean hasDiagramType = diagramType != null;
        boolean hasTitle = title != null && !title.isBlank();

        if (hasDiagramType && hasTitle) {
            return repository.findByOwnerIdAndDiagramTypeAndTitleContainingIgnoreCase(
                    ownerId, diagramType.name(), title, pageRequest, type);
        }
        if (hasDiagramType) {
            return repository.findByOwnerIdAndDiagramType(ownerId, diagramType.name(), pageRequest, type);
        }
        if (hasTitle) {
            return repository.findByOwnerIdAndTitleContainingIgnoreCase(ownerId, title, pageRequest, type);
        }
        return repository.findByOwnerId(ownerId, pageRequest, type);
    }

    private PageResult<DiagramSummary> toFullResult(Page<DiagramEntity> entities, long total, int page, int size) {
        return new PageResult<>(
                entities.getContent().stream().map(mapper::toDomain).map(DiagramRepositoryAdapter::summaryOf).toList(),
                page, size, total);
    }

    private static DiagramSummary summaryOf(Diagram diagram) {
        return new DiagramSummary(diagram.getId(), diagram.getTitle(), diagram.getDiagramType(),
                diagram.getVersion(), diagram.isPublic(), diagram.getOwnerId(), diagram.getUpdatedBy(),
                diagram.getCreatedAt(), diagram.getUpdatedAt());
    }
}
