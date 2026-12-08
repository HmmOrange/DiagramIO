package com.diagramio.domain.diagram;

import java.time.Instant;
import java.util.UUID;

/** Thông tin tóm tắt của sơ đồ cho danh sách: cố ý không có data để không phải đọc JSON lớn. */
public record DiagramSummary(UUID id, String title, DiagramType diagramType, Integer version, boolean isPublic,
                             UUID ownerId, UUID updatedBy, Instant createdAt, Instant updatedAt) {
}
