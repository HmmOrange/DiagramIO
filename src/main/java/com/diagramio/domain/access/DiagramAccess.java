package com.diagramio.domain.access;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.exception.DiagramNotFoundException;
import com.diagramio.domain.exception.ForbiddenException;
import com.diagramio.domain.exception.UnauthorizedException;
import java.util.Objects;
import java.util.UUID;

/**
 * Một chỗ duy nhất trả lời "sơ đồ có tồn tại không và người gọi có quyền không" cho mọi module,
 * để sơ đồ, phiên bản và chia sẻ trả cùng mã lỗi:
 * <ul>
 *   <li>không có sơ đồ: 404;</li>
 *   <li>bị từ chối và người gọi không có tài khoản lẫn link của sơ đồ này: 401 (đăng nhập có thể đổi kết quả);</li>
 *   <li>bị từ chối khi đã biết người gọi (có tài khoản, hoặc link view mà đòi sửa): 403.</li>
 * </ul>
 */
public class DiagramAccess {

    private final DiagramRepository diagramRepository;

    public DiagramAccess(DiagramRepository diagramRepository) {
        this.diagramRepository = diagramRepository;
    }

    /** Đọc sơ đồ (kèm data) và kiểm tra quyền; trả về sơ đồ nếu được phép. Dùng khi cần nội dung sơ đồ. */
    public Diagram require(UUID diagramId, Caller caller, Permission permission) {
        if (diagramRepository.supportsVersionedLookup()) {
            DiagramAccessInfo info = requireAccess(diagramId, caller, permission);
            return load(info, caller, permission);
        }
        Diagram diagram = diagramRepository.findById(requireId(diagramId))
                .orElseThrow(() -> notFound(diagramId));
        check(diagram.accessInfo(), caller, permission);
        return diagram;
    }

    /**
     * Đọc nội dung sơ đồ sau khi đã kiểm tra quyền bằng {@link #requireAccess}: dùng lại {@code version}
     * đã biết để tầng cache (ADR-006) không phải truy vấn {@code findAccessInfo} lần hai và sẵn sàng cho
     * ETag (ADR-008). Nếu sơ đồ vừa đổi version giữa hai bước, kiểm tra lại quyền trên trạng thái mới.
     */
    public Diagram load(DiagramAccessInfo info, Caller caller, Permission permission) {
        UUID id = requireId(info == null ? null : info.id());
        Diagram diagram = (info.version() != null
                ? diagramRepository.findById(id, info.version())
                : diagramRepository.findById(id))
                .orElseThrow(() -> notFound(id));
        if (!Objects.equals(diagram.getVersion(), info.version())) {
            check(diagram.accessInfo(), caller, permission);
        }
        return diagram;
    }

    /**
     * Chỉ kiểm tra quyền, không đọc data của sơ đồ. Dùng khi chỉ cần biết người gọi có quyền không
     * (xóa sơ đồ, xem lịch sử phiên bản, quản lý link chia sẻ).
     */
    public DiagramAccessInfo requireAccess(UUID diagramId, Caller caller, Permission permission) {
        DiagramAccessInfo info = diagramRepository.findAccessInfo(requireId(diagramId))
                .orElseThrow(() -> notFound(diagramId));
        check(info, caller, permission);
        return info;
    }

    private void check(DiagramAccessInfo diagram, Caller caller, Permission permission) {
        if (permission.isGrantedTo(caller, diagram)) {
            return;
        }
        if (!caller.hasIdentityFor(diagram)) {
            throw new UnauthorizedException("Authentication required");
        }
        throw new ForbiddenException(permission.deniedMessage());
    }

    private static UUID requireId(UUID diagramId) {
        if (diagramId == null) {
            throw new DiagramNotFoundException("Diagram not found");
        }
        return diagramId;
    }

    private static DiagramNotFoundException notFound(UUID diagramId) {
        return new DiagramNotFoundException("Diagram not found: " + diagramId);
    }
}
