# ADR-011: Trả 413 trước khi parse body

- **Trạng thái:** Proposed
- **Người phụ trách:** A
- **Mục PLAN:** 11 (tầng 1, P0)
- **Phụ thuộc:** ADR-017
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Filter kiểm `Content-Length` và đếm byte (kể cả chunked) trước Jackson; `StreamReadConstraints`; nginx `client_max_body_size` và `error_page 413` JSON là lớp thứ hai.

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-deploy.ipynb`, điều kiện đạt, kết quả.
