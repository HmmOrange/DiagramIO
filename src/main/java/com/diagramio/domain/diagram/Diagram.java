package com.diagramio.domain.diagram;

import com.diagramio.domain.access.DiagramAccessInfo;
import java.time.Instant;
import java.util.UUID;

/** Pure domain model for a diagram. */
public class Diagram {

    private UUID id;
    private String title;
    private DiagramType diagramType;
    private DiagramData data;
    private Integer version;
    private boolean isPublic;
    private UUID ownerId;
    private UUID updatedBy;
    private Instant createdAt;
    private Instant updatedAt;

    public Diagram() {
    }

    public Diagram(UUID id, String title, DiagramType diagramType, DiagramData data, Integer version,
                   boolean isPublic, UUID ownerId, UUID updatedBy, Instant createdAt, Instant updatedAt) {
        this.id = id;
        this.title = title;
        this.diagramType = diagramType;
        this.data = data;
        this.version = version;
        this.isPublic = isPublic;
        this.ownerId = ownerId;
        this.updatedBy = updatedBy;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }

    public boolean isOwner(UUID userId) {
        return ownerId != null && ownerId.equals(userId);
    }

    /** Phần dùng để kiểm tra quyền, không kèm data. */
    public DiagramAccessInfo accessInfo() {
        return new DiagramAccessInfo(id, ownerId, isPublic, version);
    }

    /**
     * Đổi metadata (tên, loại). Tách khỏi nội dung vì hai phần thay đổi theo cách khác nhau:
     * metadata ít đổi, nội dung đổi liên tục (pha 2: sửa theo từng thao tác, cộng tác thời gian thực).
     */
    public void updateMetadata(String title, DiagramType diagramType, UUID changedBy, Instant changedAt) {
        this.title = title;
        this.diagramType = diagramType;
        touch(changedBy, changedAt);
    }

    /**
     * Thay toàn bộ nội dung (nodes, edges). Mọi thay đổi nội dung (cập nhật sơ đồ, khôi phục phiên bản)
     * đi qua đúng phương thức này, để pha 2 thêm sửa theo thao tác, sự kiện hay cache ở một chỗ.
     */
    public void replaceContent(DiagramData newData, UUID changedBy, Instant changedAt) {
        this.data = newData;
        touch(changedBy, changedAt);
    }

    /** changedBy là người đăng nhập, null nếu sửa qua link mà không đăng nhập. */
    private void touch(UUID changedBy, Instant changedAt) {
        this.updatedBy = changedBy;
        this.updatedAt = changedAt;
    }

    public UUID getId() { return id; }
    public void setId(UUID id) { this.id = id; }
    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }
    public DiagramType getDiagramType() { return diagramType; }
    public void setDiagramType(DiagramType diagramType) { this.diagramType = diagramType; }
    public DiagramData getData() { return data; }
    public void setData(DiagramData data) { this.data = data; }
    public Integer getVersion() { return version; }
    public void setVersion(Integer version) { this.version = version; }
    public boolean isPublic() { return isPublic; }
    public void setPublic(boolean isPublic) { this.isPublic = isPublic; }
    public UUID getOwnerId() { return ownerId; }
    public void setOwnerId(UUID ownerId) { this.ownerId = ownerId; }
    public UUID getUpdatedBy() { return updatedBy; }
    public void setUpdatedBy(UUID updatedBy) { this.updatedBy = updatedBy; }
    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant createdAt) { this.createdAt = createdAt; }
    public Instant getUpdatedAt() { return updatedAt; }
    public void setUpdatedAt(Instant updatedAt) { this.updatedAt = updatedAt; }
}
