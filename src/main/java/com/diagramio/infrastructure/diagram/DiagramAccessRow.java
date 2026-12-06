package com.diagramio.infrastructure.diagram;

import java.util.UUID;

/** Projection của DiagramEntity chỉ gồm các cột dùng để kiểm tra quyền (không có data). */
public record DiagramAccessRow(UUID id, UUID ownerId, boolean isPublic) {
}
