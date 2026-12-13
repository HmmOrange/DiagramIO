# ADR-006: Cache sơ đồ (Caffeine, Redis)

- **Trạng thái:** Proposed
- **Người phụ trách:** C
- **Mục PLAN:** 6 (tầng 4, P2)
- **Phụ thuộc:** ADR-001, ADR-003, ADR-016
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Chỉ làm khi số đo cho thấy index và ETag chưa đủ. `CachingDiagramRepository` (decorator), khóa `diagram:{id}:v{version}`, `maximumWeight` theo byte. Redis chỉ khi đo chứng minh. Cờ `app.features.cache.*`.

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-read-cache.ipynb`, điều kiện đạt, kết quả.
