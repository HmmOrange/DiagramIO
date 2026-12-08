package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.PageResult;
import com.diagramio.domain.access.DiagramAccessInfo;
import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.diagram.DiagramSummary;
import com.diagramio.domain.diagram.DiagramType;
import com.diagramio.domain.exception.OptimisticLockConflictException;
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

    public DiagramRepositoryAdapter(DiagramJpaRepository repository, DiagramMapper mapper) {
        this.repository = repository;
        this.mapper = mapper;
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
        return repository.findAccessById(id)
                .map(row -> new DiagramAccessInfo(row.id(), row.ownerId(), row.isPublic()));
    }

    @Override
    public PageResult<DiagramSummary> findByOwnerId(UUID ownerId, DiagramType diagramType, String title,
                                                    int page, int size) {
        return toResult(findPage(ownerId, diagramType, title, newestFirst(page, size)), page, size);
    }

    @Override
    public PageResult<DiagramSummary> findPublicDiagrams(int page, int size) {
        return toResult(repository.findByIsPublicTrue(newestFirst(page, size)), page, size);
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

    private Page<DiagramSummaryRow> findPage(
            UUID ownerId, DiagramType diagramType, String title, PageRequest pageRequest) {
        boolean hasDiagramType = diagramType != null;
        boolean hasTitle = title != null && !title.isBlank();

        if (hasDiagramType && hasTitle) {
            return repository.findByOwnerIdAndDiagramTypeAndTitleContainingIgnoreCase(
                    ownerId, diagramType.name(), title, pageRequest);
        }
        if (hasDiagramType) {
            return repository.findByOwnerIdAndDiagramType(ownerId, diagramType.name(), pageRequest);
        }
        if (hasTitle) {
            return repository.findByOwnerIdAndTitleContainingIgnoreCase(ownerId, title, pageRequest);
        }
        return repository.findByOwnerId(ownerId, pageRequest);
    }
}
