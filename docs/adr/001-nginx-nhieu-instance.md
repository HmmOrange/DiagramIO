# ADR-001: Nginx gateway trước nhiều instance app

- **Trạng thái:** Proposed
- **Người phụ trách:** A
- **Mục PLAN:** 1 (tầng 3, P1)
- **Phụ thuộc:** ADR-012, ADR-011, ADR-013, ADR-015
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Nginx lo TLS, `client_max_body_size`, `limit_req`, cân bằng tải (`least_conn`), ghi đè `X-Forwarded-*`. Rate limit Bucket4j nằm trong bộ nhớ từng instance (ADR-024) nên giới hạn thực tế bị nhân lên khi chạy nhiều bản.

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-deploy.ipynb`, điều kiện đạt, kết quả.
