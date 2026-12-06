package com.diagramio.domain.access;

import java.util.UUID;

/**
 * Phần của sơ đồ đủ để quyết định quyền truy cập: id, owner, công khai hay không.
 * Cố ý không có data nên kiểm tra quyền không phải đọc JSON lớn của sơ đồ.
 */
public record DiagramAccessInfo(UUID id, UUID ownerId, boolean isPublic) {

    public boolean isOwner(UUID userId) {
        return ownerId != null && ownerId.equals(userId);
    }
}
