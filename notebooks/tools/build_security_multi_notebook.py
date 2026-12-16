"""Dung notebooks/diagramio-security-multi.ipynb tu secmulti/lib.py + secmulti/report.py + cac o ben duoi.

  python notebooks/tools/build_security_multi_notebook.py

Sua logic kiem thu thi sua secmulti/*.py (chay thu duoc o may), roi chay lai script nay.
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "diagramio-security-multi.ipynb"
cells = []


def lines(text):
    parts = text.strip("\n").split("\n")
    return [p + "\n" for p in parts[:-1]] + [parts[-1]]


def md(t):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": lines(t)})


def code(t):
    cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": lines(t)})


def writefile(name):
    body = (ROOT / "secmulti" / name).read_text().rstrip("\n")
    code(f"%%writefile secmulti/{name}\n{body}")


md("""
# DiagramIO — Bảo mật và khả năng chịu lỗi của các tính năng triển khai mới (notebook B)

Notebook `diagramio.ipynb` kiểm tra bảo mật trên **một** app. Notebook này kiểm tra lại những gì **chỉ xuất hiện khi triển khai thật**:
Nginx gateway (ADR-001, ADR-011, ADR-013) + **3 replica** app (ADR-024 limiter theo từng instance) + **bốn chế độ cache** sơ đồ
(`off`, `caffeine`, `redis`, `tiered`; ADR-006). Không sửa `src/` hay harness cũ; chỉ dùng Docker Compose của repo.

| # | Kiểm tra | Điều kiện đạt |
|---|---|---|
| T1 | Rate limit khi có N replica (chạy 1 lần): đo số lần login thực sự lọt qua trong 1 cửa sổ, trực tiếp từng replica và qua gateway | Mỗi replica giữ đúng giới hạn riêng; tổng qua gateway không vượt trần `limit_req` và không vượt N x giới hạn app. Báo **giới hạn hiệu dụng so với cấu hình** |
| T2 | 20 `POST /auth/refresh-token` song song cùng 1 token (ADR-023/010) | Đúng 1 thành công, 19 còn lại 401; dùng lại token đã xoay -> 401; token mới cùng family cũng chết (ADR-010) |
| T3 | Flood login (đúng và sai mật khẩu) vào replica và gateway (bulkhead BCrypt, ADR-024) | Chỉ 200/401/429/503, 503 có `Retry-After`; `/health` luôn 200; replica không restart; login hợp lệ thành công sau flood |
| T4 | Thu hồi share: owner `DELETE` share ở replica 1, reader song song đọc qua gateway (round-robin) | Sau khi nhận 204, **0** request nào (bắt đầu sau 204) còn thấy 2xx hoặc dữ liệu; lặp 25 vòng |
| T5 | Cache x phân quyền: làm nóng cache rồi thử anonymous, stranger, VIEW token PUT, token chéo sơ đồ, gỡ công khai; `redis`/`tiered` thử lại khi Redis dừng | Không rò rỉ; 401/403/404 ở mọi replica |
| T6 | Body 3 MiB -> 413 JSON; data > 2 MB bị từ chối; CORS preflight origin cho phép/không cho phép | Đúng mã + header ở mọi replica |

**Cổng (gate).** Bất kỳ rò rỉ, bất kỳ 5xx hoặc lỗi kết nối ngoài dự kiến (503 chỉ được phép trong T3), hoặc bất kỳ kỳ vọng nào bị vi phạm = **FAIL**.

**Ghi chú về phép đo.**
- Mọi request `/api/v1/auth/*` đi qua `limit_req 30r/m burst=20` của Nginx. Harness mô hình hóa bucket này và chờ cho đủ slot để 429 của Nginx không che kết quả test; T1 thì đo chính 429 đó.
- Phần "trực tiếp từng replica" dùng IP bridge của container (Linux). Nếu host không tới được (Docker Desktop) thì phần này được bỏ qua và ghi rõ, các test còn lại vẫn chạy qua gateway.
- ADR-010 đang `Proposed`: kiểm tra RF4 (thu hồi cả family) **dự kiến FAIL** cho tới khi tính năng được cài; đây là kết quả đúng, không phải lỗi harness.
""")

md("## 1. Cấu hình")
code('''
import os, sys, json, pathlib, subprocess

# ===================== CẤU HÌNH =====================
MODES    = 'off,caffeine,redis,tiered'    # chế độ cache cần chạy (APP_FEATURES_CACHE_MODE)
REPLICAS = 3                              # số replica app sau Nginx
QUICK    = False                          # True = chạy thử nhanh (ít vòng, cửa sổ ngắn). KHÔNG dùng để kết luận.
GATEWAY_PORT = 18090                      # cổng gateway trên 127.0.0.1
RATE_LIMIT_MODE = 'first'                 # T1 chạy ở chế độ đầu tiên (không phụ thuộc cache)
# ====================================================

os.environ.update(SEC_MODES=MODES, SEC_REPLICAS=str(REPLICAS), SEC_QUICK='1' if QUICK else '0', SEC_GATEWAY_PORT=str(GATEWAY_PORT))
root = pathlib.Path.cwd()
if not (root / 'docker-compose.yml').exists() and (root.parent / 'docker-compose.yml').exists():
    root = root.parent
assert (root / 'docker-compose.yml').exists(), 'Chạy notebook từ thư mục repo hoặc notebooks/'
os.chdir(root)
(root / 'secmulti').mkdir(exist_ok=True)
sys.path.insert(0, str(root / 'secmulti'))
docker = subprocess.run('docker info', shell=True, capture_output=True).returncode == 0
assert docker, 'Cần Docker + Docker Compose v2 (docker compose)'
print('repo:', root, '| modes:', MODES, '| replicas:', REPLICAS, '| QUICK:', QUICK)
''')
code("!pip install -q requests pandas")

md("## 2. Bộ kiểm thử (ghi ra `secmulti/`)")
writefile("lib.py")
writefile("report.py")

md("""
## 3. Dựng stack

`docker compose` dùng `docker-compose.yml` (prod) cộng một file override sinh trong `secmulti_work/` (cache mode, CORS allowlist,
gateway trên loopback, Redis). Mật khẩu CSDL và `JWT_SECRET` sinh ngẫu nhiên, lưu trong `secmulti_work/secrets.json` (không commit).
Mỗi chế độ tạo lại app + gateway để bucket limiter và DNS upstream sạch.
""")
code('''
import importlib, lib, report
importlib.reload(lib)
lib.build()
print('image app đã build')
''')

md("## 4. Chạy từng chế độ cache")
code('''
import time
t0 = time.time()
modes = lib.MODES
try:
    for i, mode in enumerate(modes):
        lib.run_mode(mode, first=(i == 0 and RATE_LIMIT_MODE == 'first') or RATE_LIMIT_MODE == mode)
finally:
    lib.save()
print(f'xong sau {(time.time() - t0) / 60:.1f} phút')
''')

md("## 5. Kết quả")
md("### 5.1 Bảng tổng hợp theo chế độ cache")
code('''
summ = report.summary()
display(summ)
display(report.table().pivot(index='test', columns='mode', values='fail').fillna(0).astype(int).rename_axis('số check FAIL'))
''')
md("### 5.2 Rate limit khi có nhiều replica: hiệu dụng so với cấu hình")
code('''
r = lib.INFO.get('rate')
if not r:
    print('T1 chưa chạy')
else:
    import pandas as pd
    N = r['replicas']
    rows = [
        ('IP, login, cấu hình/instance (ip-limit)', r['cfg_ip'], '-'),
        ('IP, login, hiệu dụng NẾU limiter dùng chung', r['cfg_ip'], '-'),
        ('IP, login, tối đa theo N x ip-limit', N * r['cfg_ip'], '-'),
        ('IP, tổng đo trực tiếp qua N replica (không Nginx)', r.get('direct_ip_total', 'n/a'), r.get('direct_per_replica')),
        ('IP, qua gateway, cửa sổ %ds (đo)' % r['gateway_ip']['seconds'], r['gateway_ip']['passed'], r['gateway_ip']),
        ('Trần của Nginx limit_req (burst+1 + rate x cửa sổ)', r['nginx_cap'], '30r/m burst=20'),
        ('Principal, cấu hình/instance', r['cfg_principal'], '-'),
        ('Principal, tổng đo trực tiếp qua N replica', r.get('direct_principal_total', 'n/a'), '-'),
        ('Principal, qua gateway (đo)', r['gateway_principal']['passed'], r['gateway_principal']),
    ]
    display(pd.DataFrame(rows, columns=['đại lượng', 'giá trị', 'chi tiết']))
    print('Kết luận: limiter của app đếm RIÊNG từng replica, nên tổng lọt qua có thể tới N x giới hạn cấu hình (đo trực tiếp);')
    print('qua gateway, limit_req của Nginx (theo IP) chặn trước, nên giới hạn hiệu dụng theo IP là min(trần Nginx, N x ip-limit).')
    print('Giới hạn theo principal (email) thì Nginx không thấy, nên giới hạn hiệu dụng vẫn là tới N x principal-limit.')
''')
md("### 5.3 Flood BCrypt, thu hồi share, refresh song song")
code('''
import pandas as pd
display(pd.DataFrame(lib.INFO.get('flood', {})).T)
display(pd.DataFrame(lib.INFO.get('revocation', {})).T)
display(pd.DataFrame(lib.INFO.get('refresh', {})).T.fillna(0))
''')
md("### 5.4 Các check FAIL và 5xx ngoài dự kiến")
code('''
f = report.failures()
print('FAIL:', len(f))
display(f)
import pandas as pd
print('5xx / lỗi kết nối ngoài dự kiến:', len(lib.BAD5XX))
display(pd.DataFrame(lib.BAD5XX))
''')

md("## 6. Cổng và dọn dẹp")
code('''
ok = report.gate()
print('GATE:', 'PASS' if ok else 'FAIL')
assert ok, 'Có rò rỉ, 5xx ngoài dự kiến hoặc kỳ vọng bị vi phạm; xem 5.4'
''')
code('''
# Dọn: xóa container và volume của project secmulti (đặt CLEAN = False để giữ lại xem log).
CLEAN = True
if CLEAN:
    lib.down(volumes=True)
''')

nb = {"cells": cells, "nbformat": 4, "nbformat_minor": 4,
      "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                   "language_info": {"name": "python"}}}
OUT.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n")
print(f"{OUT}: {len(cells)} o ({sum(c['cell_type'] == 'code' for c in cells)} code)")
