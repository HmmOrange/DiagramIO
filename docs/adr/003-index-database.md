# ADR-003: Rà soát và bổ sung index

- **Trạng thái:** Proposed
- **Người phụ trách:** B
- **Mục PLAN:** 3 (tầng 2, P1)
- **Phụ thuộc:** ADR-015
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Dùng `pg_stat_statements`, thêm index `diagram_shares(diagram_id)`, partial index `WHERE is_public`, index owner `(owner_id, updated_at DESC, id DESC)` (V4 hiện là `id ASC`), `pg_trgm`. Migration V10–V19. Không đụng `refresh_tokens` (thuộc C). Kiểm bằng `EXPLAIN (ANALYZE, BUFFERS)`.

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-data.ipynb`, điều kiện đạt, kết quả.
