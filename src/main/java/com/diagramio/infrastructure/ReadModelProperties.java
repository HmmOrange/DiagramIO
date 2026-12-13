package com.diagramio.infrastructure;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/**
 * Cờ ablation cho các mô hình đọc nhẹ đã có từ trước (ADR-025, ADR-026), đọc từ {@code app.features.readmodel.*}.
 *
 * <p>Mặc định bật để giữ hành vi hiện tại. Tắt một cờ thì adapter đọc như upstream (Phase 1): nạp cả sơ đồ
 * hoặc snapshot kèm cột {@code data} rồi mới lấy phần cần dùng. Kết quả trả về giống hệt nhau, chỉ chi phí đọc khác.
 *
 * @param access   kiểm quyền bằng projection {@code (id, ownerId, isPublic)} thay vì nạp cả sơ đồ
 * @param list     danh sách sơ đồ (của owner, công khai) bằng projection, một lượt truy vấn trang + đếm
 * @param versions lịch sử phiên bản bằng projection, không đọc {@code data} của snapshot
 */
@ConfigurationProperties(prefix = "app.features.readmodel")
public record ReadModelProperties(
        @DefaultValue("true") boolean access,
        @DefaultValue("true") boolean list,
        @DefaultValue("true") boolean versions) {

    /** Hành vi hiện tại: mọi mô hình đọc nhẹ đều bật. */
    public static ReadModelProperties allOn() {
        return new ReadModelProperties(true, true, true);
    }

    /** Cách đọc của upstream: mọi mô hình đọc nhẹ đều tắt. */
    public static ReadModelProperties allOff() {
        return new ReadModelProperties(false, false, false);
    }
}
