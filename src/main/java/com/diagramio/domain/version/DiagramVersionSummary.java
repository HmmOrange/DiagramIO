package com.diagramio.domain.version;

import java.time.Instant;
import java.util.UUID;

/** Một dòng của lịch sử phiên bản: cố ý không có data để danh sách không phải đọc các snapshot JSON lớn. */
public record DiagramVersionSummary(UUID id, int versionNumber, String note, UUID createdBy, Instant createdAt) {
}
