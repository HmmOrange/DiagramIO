# ADR-012: File deploy và quản lý secret

- **Trạng thái:** Proposed
- **Người phụ trách:** A
- **Mục PLAN:** 12 (tầng 1, P0)
- **Phụ thuộc:** ADR-017
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Bỏ `secretpassword` mặc định, không mở cổng 5432 ra host, vô hiệu user mẫu bằng migration mới, gỡ `container_name`/`ports` của app; `.env.example`; tách role DB `migrator`/`app`; profile `dev`/`prod`; hardening container; gitleaks và trivy trong CI.

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-deploy.ipynb`, điều kiện đạt, kết quả.
