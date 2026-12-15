# ADR-018: Backup, replica và sharding cho DB

- **Trạng thái:** Proposed
- **Người phụ trách:** A + B
- **Mục PLAN:** 18 (tầng 5, P3)
- **Phụ thuộc:** ADR-003, ADR-006, ADR-015
- **Cờ:** A bật lưu WAL bằng `docker-compose.pitr.yml`. Compose mặc định giữ nguyên.

## Bối cảnh

Nếu xóa nhầm dữ liệu, replica có thể chép luôn thao tác xóa. A cần khôi phục cả cụm
đến mốc ngay trước sự cố. ADR chung vẫn Proposed vì phần của B gồm replica, PgBouncer
và partition `diagram_versions` còn phụ thuộc tải DB sau khi có index và cache.

## Quyết định

Phần A dùng [PITR của PostgreSQL 15](https://www.postgresql.org/docs/15/continuous-archiving.html).
[Compose](../../docker-compose.pitr.yml) bật `wal_level=replica`, `archive_mode=on`,
`archive_timeout=60s`. [Script archive](../../deploy/backup/archive.sh) ghi file tạm
trên cùng volume rồi tạo hard link. Tên trùng chỉ thành công nếu nội dung giống nhau.
[Script base](../../deploy/backup/base.sh) tạo [base backup](https://www.postgresql.org/docs/15/app-pgbasebackup.html)
với WAL streaming và chỉ đánh dấu verified khi `pg_verifybackup` thành công.
Lưu trên volume external riêng cho từng cụm. Chỉ PostgreSQL và bước chuẩn bị volume có quyền ghi.

## Phương án đã cân nhắc

`pg_dump` hữu ích khi cần lấy riêng một bảng nhưng không phát lại WAL tới mốc đã chọn.
Lưu ngay trong volume chính sẽ mất cả bản sao khi mất volume đó.

## Hệ quả

Phải giữ chuỗi WAL liên tục từ bản nền cũ nhất cần khôi phục. Theo dõi dung lượng
cả hai volume, `pg_stat_archiver.failed_count`, `last_archived_wal` và thời gian từ lần
backup thành công. Archive lỗi kéo dài có thể làm đầy `pg_wal`. Không dùng lại kho WAL
cũ cho cụm khởi tạo lại. Mã hóa bản sao lưu ngoài máy và hạn chế quyền đọc vì bản sao
chứa toàn bộ dữ liệu. Volume riêng cùng máy vẫn có thể mất khi máy hỏng.

### Vận hành trên Docker

Ví dụ cho project `diagramio`. Chọn cửa sổ bảo trì do thay đổi archive_mode cần khởi động
lại PostgreSQL. Dùng cùng hai file Compose cho các lần quản lý stack có PITR.

```sh
docker volume create diagramio_backups
docker compose -p diagramio -f docker-compose.yml -f docker-compose.pitr.yml up -d --wait --scale app=2
docker compose -p diagramio -f docker-compose.yml -f docker-compose.pitr.yml exec -T -u postgres postgres sh /opt/backup/base.sh
```

Lên lịch lệnh cuối hằng ngày trong thư mục repo và cảnh báo nếu mã thoát khác 0.
Ghi lại đường dẫn bản nền đã kiểm tra. Trước đợt thay đổi có rủi ro, dùng tài khoản
quản trị tạo mốc có tên duy nhất sau khi bản nền hoàn tất. Ví dụ trong psql

```sql
SELECT pg_create_restore_point('before_change_20261214');
SELECT pg_switch_wal();
SELECT last_archived_wal, last_archived_time, failed_count FROM pg_stat_archiver;
```

Xác nhận đã có segment chứa mốc trong kho WAL. Khi cần khôi phục, cô lập ứng dụng
và giữ nguyên dữ liệu nguồn. Ví dụ dưới đây dùng volume **mới**, kho chỉ đọc và
đúng image PostgreSQL lấy từ Compose. Đặt `BASE` thành đường dẫn mà script base in ra.

```sh
set -eu
IMAGE=$(docker compose -p diagramio config --format json | jq -er .services.postgres.image)
RECOVERY=$(docker volume create)
docker run --rm --network none -u postgres -v diagramio_backups:/backup:ro \
  -v "$RECOVERY:/var/lib/postgresql/data" -v "$PWD/deploy/backup:/opt/backup:ro" \
  "$IMAGE" sh /opt/backup/restore.sh "${BASE:?set BASE}" before_change_20261214 /var/lib/postgresql/data/recovered
docker run -d --network none --name diagramio-recovery -v diagramio_backups:/backup:ro \
  -v "$RECOVERY:/var/lib/postgresql/data" -e PGDATA=/var/lib/postgresql/data/recovered \
  "$IMAGE" postgres -c listen_addresses=''
docker logs diagramio-recovery
```

Chỉ khởi động sau khi [restore.sh](../../deploy/backup/restore.sh) thành công.
Script từ chối thư mục đích đã tồn tại. Kiểm tra log dừng đúng mốc, dùng
`docker exec -it diagramio-recovery psql -U <admin> -d <db>` xác nhận
`SELECT pg_is_in_recovery()` trả false và đối soát dữ liệu. Trước khi chuyển app,
kiểm tra lại quyền, phiên và link đã thu hồi sau mốc, thiết lập kho WAL mới và
sao lưu nền mới. Ví dụ chỉ diễn tập, không tự chuyển lưu lượng.

## Kiểm chứng

Ngày 14/12/2026, [notebook](../../notebooks/diagramio-deploy.ipynb) chạy PostgreSQL
15.15 trên Windows với chính ba script shell. Bản nền có hàng 1. Ghi hàng 2 rồi tạo
mốc `before_delete`, xóa cả hai, kiểm tra bảng trống, ép chuyển WAL và đợi archive.
Dừng nguồn trước khi khôi phục sang thư mục khác. Sau promote đọc lại **2/2 hàng**.
Hàng 2 chứng minh đã phát lại WAL sau bản nền.

- **RPO** đề xuất 60 giây khi archive hoạt động bình thường. Trong bài đo, mốc được
  chọn trước lúc xóa khoảng 1,125 giây, mất 0 giao dịch hợp lệ. Lượt này ép chuyển WAL
  nên chưa chứng minh giới hạn 60 giây khi máy nguồn chết đột ngột.
- **RTO** đo được 2,235 giây từ lúc kiểm tra lại bản nền đến lúc truy vấn đủ hai hàng.
  Chưa tính phát hiện sự cố, tải bản sao từ xa và chuyển ứng dụng. Không suy ra RTO
  production từ cụm hai hàng.
- Đã thử archive lặp và xung đột tên. File khác nội dung bị từ chối, bản cũ còn nguyên.
  Đã kiểm tra Compose config. Chưa chạy quy trình container trên Docker Engine.
