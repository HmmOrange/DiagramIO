"""Sinh notebooks/diagramio-deploy.ipynb với Python 3, không cần chạy Jupyter."""
import json
from pathlib import Path


def cell(kind, text):
    data = {"cell_type": kind, "metadata": {}, "source": text.strip().splitlines(keepends=True)}
    if kind == "code":
        data.update(execution_count=None, outputs=[])
    return data


cells = [
    cell("markdown", """
# DiagramIO · Kiểm chứng triển khai

## ADR-011 · Giới hạn request body

Chạy từ thư mục repo hoặc `notebooks/` với Python 3 và `requests`. Dùng môi trường A riêng,
không chạy trên hệ thống đang phục vụ người dùng. Chuẩn bị `.env` theo README rồi chạy

```sh
docker compose -p a -f docker-compose.yml -f docker-compose.a.yml up --build --wait
```

Gửi cùng một body 3 MiB qua hai đường và hai cách truyền. Mong đợi HTTP 413 và JSON
đúng cấu trúc ngay cả khi body bắt đầu bằng một đối tượng JSON hoàn chỉnh.
"""),
    cell("code", """
import os
from pathlib import Path
import subprocess
import sys
import requests

root = Path.cwd()
if root.name == "notebooks":
    root = root.parent
sys.path.insert(0, str(root / "notebooks/tools"))
import bench_meta as bm

compose = ["docker", "compose", "-p", "a", "-f", "docker-compose.yml", "-f", "docker-compose.a.yml"]
log = os.getenv("A_APP_LOG")
app_log = (Path(log).read_text(encoding="utf8", errors="replace") if log else
           subprocess.check_output(compose + ["logs", "--no-color", "app"], cwd=root, encoding="utf8"))
flags = bm.flags_from_log(app_log)
bm.check_flags({"data.snapshot-db-copy": True}, flags)
ports = {k: int(os.getenv(f"A_{k}_PORT", default))
         for k, default in (("APP", 18080), ("GATEWAY", 18082), ("MANAGEMENT", 18081))}
urls = {k: f"http://127.0.0.1:{port}" for k, port in ports.items()}
print(ports, flags)
"""),
    cell("code", """
# Dùng đường không có limit_req để 429 không che mất kết quả 413.
path = "/api/v1/diagrams"
payload = b"{}" + b" " * (3 * 1024 * 1024 - 2)

def probe(target, chunked):
    chunks = (payload[i:i+16384] for i in range(0, len(payload), 16384))
    r = requests.post(urls[target] + path + "?probe=1", timeout=15, allow_redirects=False,
                      headers={"Content-Type": "application/json"}, data=chunks if chunked else payload)
    if chunked:
        assert r.request.headers["Transfer-Encoding"] == "chunked"
    else:
        assert int(r.request.headers["Content-Length"]) == len(payload)
    assert r.status_code == 413 and r.headers["Content-Type"].startswith("application/json")
    error = r.json()
    assert error["path"] == path and error["status"] == 413 and error["timestamp"]
    assert error["error"] == "Payload Too Large"
    assert error["message"] == "Request body exceeds 2162688 bytes"

def batch(n):
    for target in ("APP", "GATEWAY"):
        for chunked in (False, True):
            for _ in range(n):
                probe(target, chunked)

batch(2)  # làm nóng cả bốn trường hợp
"""),
    cell("markdown", """
### Heap JVM

Ghi tổng heap đang dùng từ Prometheus sau từng đợt. Mẫu tức thời có thể tăng trước khi GC chạy.
Nếu chạy JAR riêng trên máy có JDK, có thể đặt `A_APP_LOG` trỏ tới log khởi động và
`A_TEST_JVM_PID` trỏ tới đúng JVM thử nghiệm để yêu cầu GC trước mỗi mẫu bằng `jcmd`.
Chỉ so sánh các mẫu cùng chế độ. Số đo sau GC phản ánh bộ nhớ còn giữ lại, không đo đỉnh cấp phát.
"""),
    cell("code", """
pid = os.getenv("A_TEST_JVM_PID")
def heap_mib():
    if pid:
        assert pid.isdecimal()
        subprocess.run(["jcmd", pid, "GC.run"], stdout=subprocess.PIPE, check=True, timeout=30)
    r = requests.get(urls["MANAGEMENT"] + "/actuator/prometheus", timeout=10,
                     headers={"Accept": "text/plain"})
    r.raise_for_status()
    values = [float(line.rsplit("}", 1)[1].split()[0]) for line in r.text.splitlines()
              if line.startswith("jvm_memory_used_bytes{") and 'area="heap"' in line]
    assert values, "Thiếu metric JVM heap"
    return round(sum(values) / 2**20, 3)

heap_mib()  # làm nóng endpoint đo
samples = [heap_mib()]
for _ in range(3):
    batch(5)
    samples.append(heap_mib())
    print(f"{20 * (len(samples)-1)} request đạt 413, heap (MiB) {samples[-1]}")

meta = bm.run_meta("ADR-011", flags, repo=root, body_bytes=len(payload), requests_413=60,
                   heap_mib=samples, explicit_gc=bool(pid), ports=ports)
print("Heap (MiB)", samples)
print(bm.save_run_meta(root / "target/results/adr011", meta))
"""),
    cell("markdown", """
## ADR-013 · CORS qua Nginx

Chạy sau ô cấu hình. Môi trường riêng của A cho phép origin Playwright trên loopback.
Kiểm tra OPTIONS không cần token, origin lạ, header và phương thức không hợp lệ cùng GET cùng origin.
"""),
    cell("code", """
import deploy_checks as checks

cors_result = checks.cors(urls["GATEWAY"])
print(cors_result)
bm.save_run_meta(root / "target/results/adr013", bm.run_meta("ADR-013", flags, repo=root, cors=cors_result))
"""),
    cell("markdown", """
## ADR-001 · Replica và mất một tiến trình

Các ô lab dưới đây chạy độc lập với stack Compose. Build JAR trước bằng
`./mvnw -DskipTests package`. Cần JDK 21 (java, javac), Nginx 1.30.9, PostgreSQL 15
(initdb, pg_ctl), Python 3.12 với requests và psutil. Đặt PG_BIN là thư mục bin của PostgreSQL,
NGINX_BIN là đường dẫn tuyệt đối tới nginx nếu chúng chưa có trong PATH.

Lab tự tạo database và tiến trình trên loopback. Không dừng container của người dùng.
Mỗi cấu hình đo một GET public với 4 client, làm nóng 2 giây rồi đo 5 giây. Đếm mã trả về
và phân bố upstream. Kịch bản cuối dừng đột ngột một JVM ngẫu nhiên giữa lượt đo 8 giây.
"""),
    cell("code", """
from pathlib import Path
import sys

root = Path.cwd()
if root.name == "notebooks":
    root = root.parent
sys.path.insert(0, str(root / "notebooks/tools"))
sys.path.insert(0, str(root / "scripts"))
from deploy_lab import Lab
import deploy_checks as checks
"""),
    cell("code", """
with Lab() as lab:
    lab.record("ADR-013", cors=checks.cors(lab.url))
    checks.replicas(lab)
"""),
    cell("markdown", """
## ADR-009 · Gzip cho JSON

Chạy ô import lab phía trên. Cùng URL sơ đồ 3.000 node, thay Accept-Encoding giữa
identity và gzip. So sánh byte body trước giải nén, kiểm nội dung giống hệt và tính
CPU user + system của Nginx cho mỗi nhóm 120 GET. Không tính header hoặc CPU của client.
"""),
    cell("code", """
with Lab() as lab:
    checks.compression(lab)
"""),
    cell("markdown", """
## ADR-002 · Thay từng replica khi đang tải

Chạy ô import lab. Hai JVM cũ được thay bằng hai JVM mới cùng JAR qua cùng hàm roll
với script Compose. Đợi worker Nginx cũ thoát và kiểm nhật ký graceful shutdown.
Không gọi Docker trong ô này. Mọi GET phải trả 200, kể cả lúc chuyển lưu lượng.
Client được kết nối lại một lần nếu GET gặp ConnectionError, đếm riêng trong
`connection_retries`. Không thử lại HTTP 5xx. Xem cả kết quả không thử lại trong ADR-002.
"""),
    cell("code", """
with Lab() as lab:
    checks.rolling(lab)
"""),
    cell("markdown", """
## ADR-018 · Backup và khôi phục tới một thời điểm

Chạy ô import lab, cần bộ công cụ PostgreSQL 15 đầy đủ và sh (Windows dùng Git for Windows).
Cụm tạm lưu hàng 1 trong base backup, ghi hàng 2, tạo mốc trước khi xóa cả hai, rồi
chờ WAL lưu xong. Dừng cụm nguồn, khôi phục vào thư mục mới, kiểm tra hai hàng sau promote.
Đo khoảng cách từ mốc đã chọn tới lúc xóa và thời gian từ kiểm tra backup tới đọc lại.
Không kết nối DB của Compose.
"""),
    cell("code", """
from pitr_drill import drill

drill()
"""),
]

if __name__ == "__main__":
    output = Path(__file__).resolve().parents[1] / "diagramio-deploy.ipynb"
    notebook = {"cells": cells, "nbformat": 4, "nbformat_minor": 4,
                "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}}}
    if output.exists():
        runs = json.loads(output.read_text(encoding="utf8"))["metadata"].get("diagramio")
        if runs:
            notebook["metadata"]["diagramio"] = runs
    output.write_text(json.dumps(notebook, ensure_ascii=False, indent=1) + "\n", encoding="utf8")
