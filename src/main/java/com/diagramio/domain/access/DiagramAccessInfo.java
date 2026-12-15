package com.diagramio.domain.access;

import java.util.UUID;

/**
 * Phần của sơ đồ đủ để quyết định quyền truy cập: id, owner, công khai hay không, kèm version hiện tại.
 * Cố ý không có data nên kiểm tra quyền không phải đọc JSON lớn của sơ đồ.
 *
 * <p>{@code version} tăng mỗi khi sơ đồ đổi (kể cả tên hay trạng thái công khai), nên cặp (id, version) xác
 * định đúng một nội dung: cache sơ đồ (ADR-006) và ETag (ADR-008) dựa vào đó. null khi sơ đồ chưa được lưu.
 */
public record DiagramAccessInfo(UUID id, UUID ownerId, boolean isPublic, Integer version) {

    public boolean isOwner(UUID userId) {
        return ownerId != null && ownerId.equals(userId);
    }
}
