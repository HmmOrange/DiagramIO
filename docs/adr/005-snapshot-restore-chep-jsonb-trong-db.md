# ADR-005: Snapshot và restore chép JSONB ngay trong DB

- **Trạng thái:** Proposed
- **Người phụ trách:** B
- **Mục PLAN:** 5 (tầng 3, P2)
- **Phụ thuộc:** ADR-016
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: `INSERT ... SELECT` / `UPDATE ... FROM ... RETURNING` bằng native query trong `infrastructure`, giữ nguyên lock và transaction, `clearAutomatically`, thứ tự khóa. Cờ `app.features.data.snapshot-db-copy`. Mọi đường ghi phải tăng `version` vì ETag dựa vào nó (ADR-008).

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-data.ipynb`, điều kiện đạt, kết quả.
