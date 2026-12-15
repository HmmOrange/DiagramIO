package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.diagram.Diagram;
import java.util.Optional;
import java.util.UUID;

/**
 * Nơi giữ sơ đồ theo khóa (id, version) cho {@link CachingDiagramRepository} (ADR-006). Một (id, version) chỉ ứng
 * với một trạng thái đã commit, nên entry không bao giờ cũ và không cần xóa khi sơ đồ đổi.
 *
 * <p>Cache chỉ để tăng tốc: mọi lỗi của nơi lưu (mất kết nối, timeout, dữ liệu hỏng) phải được nuốt ở đây và coi
 * như cache miss, để request đọc thẳng CSDL thay vì lỗi.
 */
public interface DiagramCacheStore {

    /** Sơ đồ đã lưu cho đúng (id, version), hoặc rỗng nếu không có hay nơi lưu đang lỗi. Mỗi lần trả object mới. */
    Optional<Diagram> get(UUID id, int version);

    /** Lưu sơ đồ theo (id, version) của chính nó. Không chờ, không ném lỗi. */
    void put(Diagram diagram);

    /** Bỏ entry của một version không còn dùng, cho đỡ tốn bộ nhớ. Không chờ, không ném lỗi. */
    void evict(UUID id, int version);
}
