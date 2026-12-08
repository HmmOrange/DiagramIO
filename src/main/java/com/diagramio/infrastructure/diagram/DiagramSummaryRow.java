package com.diagramio.infrastructure.diagram;

import java.time.Instant;
import java.util.UUID;

/**
 * Projection của DiagramEntity cho danh sách: Spring Data chỉ SELECT các cột này, không đọc cột data.
 * Tên thành phần phải trùng tên thuộc tính của DiagramEntity.
 */
public record DiagramSummaryRow(UUID id, String title, String diagramType, Integer version, boolean isPublic,
                                UUID ownerId, UUID updatedBy, Instant createdAt, Instant updatedAt) {
}
