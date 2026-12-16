package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.diagram.Diagram;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;

/**
 * Cache hai tầng (ADR-006): tầng gần trong bộ nhớ của instance ({@link CaffeineDiagramCacheStore}), tầng chung giữa
 * mọi instance ({@link RedisDiagramCacheStore}).
 *
 * <p>Đọc tầng gần trước; trượt thì hỏi tầng chung, thấy thì chép về tầng gần để lần sau khỏi qua mạng. Ghi và bỏ
 * entry thì làm ở cả hai tầng. Khóa là (id, version) nên tầng gần không bao giờ giữ bản cũ, không cần báo xóa
 * giữa các instance. Tầng chung lỗi thì tầng gần vẫn phục vụ được, chỉ phần trượt cả hai tầng mới đọc CSDL.
 */
public class TieredDiagramCacheStore implements DiagramCacheStore {

    private final DiagramCacheStore local;
    private final DiagramCacheStore shared;

    public TieredDiagramCacheStore(DiagramCacheStore local, DiagramCacheStore shared) {
        this.local = Objects.requireNonNull(local, "local");
        this.shared = Objects.requireNonNull(shared, "shared");
    }

    @Override
    public Optional<Diagram> get(UUID id, int version) {
        Optional<Diagram> near = local.get(id, version);
        if (near.isPresent()) {
            return near;
        }
        Optional<Diagram> far = shared.get(id, version);
        far.ifPresent(local::put);
        return far;
    }

    @Override
    public void put(Diagram diagram) {
        local.put(diagram);
        shared.put(diagram);
    }

    @Override
    public void evict(UUID id, int version) {
        local.evict(id, version);
        shared.evict(id, version);
    }
}
