# ADR-007: Cache token chia sẻ và thu hồi ngay

- **Trạng thái:** Proposed
- **Người phụ trách:** C
- **Mục PLAN:** 7 (tầng 5, P3)
- **Phụ thuộc:** ADR-006, ADR-017
- **Cờ:** TODO

## Bối cảnh

TODO. Ghi chú từ PLAN.md: Mặc định không cache. Nếu làm thì Redis + tombstone, fail-closed; thu hồi phải lan tới mọi instance.

## Câu hỏi cần chốt

PLAN yêu cầu chốt các câu này trước khi làm:

- [ ] Có cache token chia sẻ không? Mặc định là không, trừ khi số đo cho thấy tra `token_hash` là nút thắt.
- [ ] Nếu cache: thời gian tối đa từ lúc thu hồi tới lúc link hết hiệu lực trên mọi instance (mục tiêu: 0)?
- [ ] Khi Redis lỗi: fail-closed (từ chối link) hay bỏ qua cache và đọc DB?

## Quyết định

TODO

## Phương án đã cân nhắc

TODO

## Hệ quả

TODO

## Kiểm chứng

TODO: kịch bản trong `notebooks/diagramio-read-cache.ipynb`, điều kiện đạt, kết quả.
