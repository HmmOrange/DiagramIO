package com.diagramio.infrastructure;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/**
 * Cờ ablation cho đường ghi dữ liệu sơ đồ (ADR-005, ADR-016), đọc từ {@code app.features.data.*}.
 *
 * <p>Mặc định tắt: snapshot/restore đọc {@code data} vào app rồi ghi lại như trước. Bật thì chép JSONB ngay trong
 * PostgreSQL bằng {@code INSERT ... SELECT} / {@code UPDATE ... FROM}, {@code data} không đi qua JVM trong lúc giữ
 * khóa dòng. Kết quả giống hệt nhau, chỉ chi phí khác.
 *
 * @param snapshotDbCopy chép snapshot/restore trong DB
 */
@ConfigurationProperties(prefix = "app.features.data")
public record DataFeatureProperties(@DefaultValue("false") boolean snapshotDbCopy) {
}
