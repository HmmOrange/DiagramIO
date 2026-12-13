# ADR-002: Graceful shutdown và rolling update

- **Trạng thái:** Proposed
- **Người phụ trách:** A
- **Mục PLAN:** 2 (tầng 4, P1)
- **Phụ thuộc:** ADR-001, ADR-015
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Đặt `timeout-per-shutdown-phase` và `stop_grace_period`; khi đang tắt thì readiness báo chưa sẵn sàng; script rolling update. A tự làm probe tối giản, không chờ Actuator (ADR-015).

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-deploy.ipynb`, điều kiện đạt, kết quả.
