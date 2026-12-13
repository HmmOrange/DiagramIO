# ADR-010: Refresh token family và phát hiện dùng lại

- **Trạng thái:** Proposed
- **Người phụ trách:** C
- **Mục PLAN:** 10 (tầng 1, P1)
- **Phụ thuộc:** ADR-017, ADR-023
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Rotation nguyên tử đã có (ADR-023). Còn thêm `family_id`, `rotated_at`, `replaced_by`, index `family_id` và `refresh_tokens(expires_at)` (V20–V29). Dùng lại token đã xoay thì thu hồi cả family.

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-read-cache.ipynb`, điều kiện đạt, kết quả.
