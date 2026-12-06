package com.diagramio.infrastructure.version;

import java.time.Instant;
import java.util.UUID;

/**
 * Projection của DiagramVersionEntity cho danh sách: Spring Data chỉ SELECT các cột này, không đọc cột data.
 * Tên thành phần phải trùng tên thuộc tính của DiagramVersionEntity.
 */
public record DiagramVersionSummaryRow(UUID id, int versionNumber, String note, UUID createdBy, Instant createdAt) {
}
