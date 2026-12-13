package com.diagramio.infrastructure.diagram;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.PostLoad;
import jakarta.persistence.PostPersist;
import jakarta.persistence.PrePersist;
import jakarta.persistence.Table;
import jakarta.persistence.Transient;
import jakarta.persistence.Version;
import java.time.Instant;
import java.util.UUID;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;
import org.springframework.data.domain.Persistable;

@Entity
@Table(name = "diagrams")
public class DiagramEntity implements Persistable<UUID> {

    @Id
    private UUID id;

    /**
     * Id do ứng dụng cấp nên không thể suy ra "mới" từ id null, còn @Version luôn khác null (domain đặt
     * version 1) nên Spring Data chọn merge (thêm một SELECT, sơ đồ mới bị báo xung đột phiên bản) và
     * Hibernate coi entity là detached khi persist. {@link #markNew()} cho adapter chọn persist: tạm bỏ
     * version để Hibernate thấy entity là mới, {@link #restoreInitialVersion()} đặt lại ngay trước khi ghi.
     * Mặc định false để cập nhật đi đường merge.
     */
    @Transient
    private boolean isNew;

    @Transient
    private Integer initialVersion;

    @Column(name = "title")
    private String title;

    @Column(name = "diagram_type")
    private String diagramType;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "data", columnDefinition = "jsonb")
    private String data;

    @Version
    private Integer version;

    @Column(name = "is_public")
    private boolean isPublic;

    @Column(name = "owner_id")
    private UUID ownerId;

    @Column(name = "updated_by")
    private UUID updatedBy;

    @Column(name = "created_at")
    private Instant createdAt;

    @Column(name = "updated_at")
    private Instant updatedAt;

    @Override
    public UUID getId() {
        return id;
    }

    @Override
    public boolean isNew() {
        return isNew;
    }

    public void markNew() {
        this.isNew = true;
        this.initialVersion = version;
        this.version = null;
    }

    @PrePersist
    void restoreInitialVersion() {
        if (version == null) {
            version = initialVersion;
        }
    }

    @PostLoad
    @PostPersist
    void markNotNew() {
        this.isNew = false;
    }

    public void setId(UUID id) {
        this.id = id;
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public String getDiagramType() {
        return diagramType;
    }

    public void setDiagramType(String diagramType) {
        this.diagramType = diagramType;
    }

    public String getData() {
        return data;
    }

    public void setData(String data) {
        this.data = data;
    }

    public Integer getVersion() {
        return version;
    }

    public void setVersion(Integer version) {
        this.version = version;
    }

    public boolean isPublic() {
        return isPublic;
    }

    public void setPublic(boolean isPublic) {
        this.isPublic = isPublic;
    }

    public UUID getOwnerId() {
        return ownerId;
    }

    public void setOwnerId(UUID ownerId) {
        this.ownerId = ownerId;
    }

    public UUID getUpdatedBy() {
        return updatedBy;
    }

    public void setUpdatedBy(UUID updatedBy) {
        this.updatedBy = updatedBy;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(Instant createdAt) {
        this.createdAt = createdAt;
    }

    public Instant getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(Instant updatedAt) {
        this.updatedAt = updatedAt;
    }
}
