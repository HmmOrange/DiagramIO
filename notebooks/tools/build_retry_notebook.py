"""Dung notebooks/diagramio-retry.ipynb tu retry/lib.py + retry/report.py + cac o ben duoi.

  python notebooks/tools/build_retry_notebook.py

Sua logic thi sua retry/*.py (chay thu duoc o may), roi chay lai script nay.
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "diagramio-retry.ipynb"
cells = []


def lines(text):
    parts = text.strip("\n").split("\n")
    return [p + "\n" for p in parts[:-1]] + [parts[-1]]


def md(t):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": lines(t)})


def code(t):
    cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": lines(t)})


def writefile(name):
    body = (ROOT / "retry" / name).read_text().rstrip("\n")
    code(f"%%writefile harness/{name}\n{body}")


md("""
# DiagramIO — Retry và idempotency ở mức API

Notebook kiểm tra **client nên thử lại như thế nào** khi gặp 409, timeout, 5xx, 401, 429, 503, và **API an toàn đến đâu khi bị thử lại**.
API **không có idempotency key**, nên mọi kết luận dưới đây là *hành vi thật đo được*, không phải hành vi mong muốn. Máy tạo tải là Python thuần (`threading` + `requests`):
các test này đo **đúng/sai và trùng lặp**, không đo thông lượng tối đa (việc đó đã có ở notebook PUT-load).

## Ngữ nghĩa thật của API (đọc từ controller/service)

| Thao tác | Bảo vệ | Hệ quả khi bị thử lại |
|---|---|---|
| `PUT /diagrams/{id}` | **bắt buộc** `version`, lệch thì 409 (`@Version`) | gửi lại cùng `version` sau khi đã áp dụng thì lần 2 nhận **409**, không áp dụng 2 lần. Nhưng client thấy 409 dù ghi của mình **đã thành công** |
| `POST /diagrams/{id}/versions` | `version` **tùy chọn**; khóa dòng sơ đồ | tạo snapshot **không làm đổi `version` sơ đồ**, nên guard không chặn lần gửi lặp: **trùng snapshot** |
| `POST …/versions/{vid}/restore` | không có tham số guard | mỗi lần gọi = 1 backup mới + `version` +1: **trùng backup**, và có thể ghi đè công việc người khác vừa làm |
| `POST /auth/refresh-token` | xoay nguyên tử (ADR-023) | token cũ bị thu hồi ngay: thử lại sau khi mất response nhận **401** |
| `/auth/*` | Bucket4j 429 + bulkhead BCrypt 503 (ADR-024) | cả hai kèm `Retry-After` |

## Năm test

| Mã | Câu hỏi | Cổng (gate) |
|---|---|---|
| **T1** | Chiến lược retry khi PUT bị 409 trên diagram nóng: không retry / retry ngay / backoff mũ + full jitter, có giới hạn lần thử. Mở rộng case H04 (H04 chỉ so thông lượng và 409) bằng kiểm tra *mất cập nhật* và *khuếch đại request* | không mất cập nhật; `version` tăng đúng 1 lần mỗi 2xx; không 5xx; số lần thử ≤ giới hạn |
| **T2** | POST `/versions` và `/restore` bị thử lại sau khi mất response: retry mù có tạo trùng không? mẫu an toàn phía client là gì? | không mất dữ liệu; mẫu an toàn tạo đúng 1 snapshot/backup và không ghi đè người khác; snapshot bất biến |
| **T3** | Giết (`kill -9`) 1 replica rồi rolling update sau Nginx khi đang tải | GET (≤1 retry) 0 lỗi; PUT có version không áp dụng 2 lần; cách an toàn không trùng; không 5xx không giải thích được |
| **T4** | Mất response của `refresh-token` rồi thử lại: lần 2 ra sao, cách đúng là gì | thử lại bị 401 (không cấp lần 2); đăng nhập lại chạy; đúng 1 thành công khi nhiều luồng cùng refresh |
| **T5** | Tuân theo `Retry-After` vs dập liên tục với 429 (rate limit) và 503 (bulkhead BCrypt) | mọi 429/503 có `Retry-After`; client tuân theo hồi phục hết; không 500/502/504 |

**Cổng tổng.** Fail nếu: mất cập nhật, **trùng im lặng ở thao tác có version guard**, hoặc 5xx không giải thích được. Các điểm yếu *đã biết và có tài liệu* của API (POST `/versions`/restore không idempotent) được ghi là **quan sát** (không làm fail), kèm cách client tránh; cổng chỉ yêu cầu **cách an toàn** phải đúng.
Trong T3, một 5xx/lỗi mạng được coi là *có giải thích* nếu rơi vào cửa sổ 10 s sau một sự cố đã chủ động gây ra (kill, đổi upstream); ngoài cửa sổ đó, hoặc bất kỳ 500 nào, là *không giải thích được*.

**Mô phỏng "mất response".** Client gửi yêu cầu, server áp dụng xong, client **bỏ kết quả** rồi coi như timeout. Đây đúng là tình huống nguy hiểm nhất của retry (server đã làm, client không biết). T3 làm thật bằng `kill -9` giữa lúc đang xử lý.
""")

md("# PHẦN A — Build & setup")
md("## A1. Cấu hình (nhập commit ở đây)")
code('''
import os, sys, json, pathlib, shutil, subprocess, time

# ===================== NHẬP COMMIT =====================
COMMIT       = ''     # commit cần đo, ví dụ 'e79b68f' — phải nằm trên main
REQUIRE_MAIN = True   # chỉ nhận commit là tổ tiên của origin/main. False chỉ để thử.
QUICK        = False  # True = rút gọn (ít editor, ít lần lặp, T3 không rolling). Số liệu KHÔNG dùng để kết luận.
RUN          = {'T1': True, 'T2': True, 'T3': True, 'T4': True, 'T5': True}   # T3 cần Docker (Nginx + Postgres)
REPO_URL     = 'https://github.com/HmmOrange/DiagramIO.git'   # hoặc đường dẫn repo local
# =======================================================

IS_KAGGLE = pathlib.Path('/kaggle').exists()
BASE = pathlib.Path('/kaggle/working/retry') if IS_KAGGLE else pathlib.Path.cwd() / 'retry_work'
os.environ['BENCH_BASE'] = str(BASE)
for d in ['results', 'work', 'logs']:
    (BASE / d).mkdir(parents=True, exist_ok=True)
pathlib.Path('harness').mkdir(exist_ok=True)
os.environ['BENCH_HARNESS'] = os.path.abspath('harness')
sys.path.insert(0, os.path.abspath('harness'))

docker_ok = subprocess.run('docker info', shell=True, capture_output=True).returncode == 0
PG_MODE = 'docker' if docker_ok else 'local'     # local: Postgres cài bằng apt (Kaggle)
if not docker_ok and RUN['T3']:
    print('Không có Docker: T3 (Nginx + replica) sẽ bị bỏ qua.')
    RUN['T3'] = False

CFG = {
    'repo_url': REPO_URL, 'require_main': REQUIRE_MAIN, 'commit': COMMIT,
    'app': {'port': 18080, 'java_opts': ['-Xms256m', '-Xmx768m']},
    'pg': {'mode': PG_MODE, 'port': 55434 if PG_MODE == 'docker' else 5432, 'user': 'postgres', 'password': 'postgres',
           'db': 'diagramio_retry', 'settings': {'max_connections': '300'}},
    # T1: N editor x `intents` lần sửa; mỗi lần sửa = GET -> nghĩ ~think_ms -> PUT. Mỗi (N, chiến lược) lặp `reps` lần.
    't1': {'N_list': [10, 25], 'intents': 12, 'think_ms': 150, 'max_attempts': 6, 'backoff_base_ms': 50, 'backoff_cap_ms': 1000, 'reps': 2},
    # T3: replicas sau Nginx; tải = readers (GET) + editors_each x2 (PUT safe/naive) + creators_each x2 (POST /versions safe/naive)
    't3': {'replicas': 3, 'app_port0': 18101, 'gw_port': 18100, 'nginx_image': 'nginx:stable-alpine',
           'java_opts': ['-Xms128m', '-Xmx384m'], 'readers': 6, 'editors_each': 2, 'creators_each': 2,
           'warm_s': 8, 'after_kill_s': 8, 'rolling': True, 'tail_s': 8, 'explain_window_s': 10},
    # T5: K client đăng nhập cùng lúc (bulkhead BCrypt = 1 slot); max_wait_s = thời gian tối đa chờ hồi phục
    't5': {'K': 16, 'max_wait_s': 60},
}
if QUICK:
    CFG['t1'].update(N_list=[10], intents=5, reps=1)
    CFG['t3'].update(replicas=2, rolling=False, warm_s=5, after_kill_s=6, tail_s=5, readers=4, editors_each=1, creators_each=1)
    CFG['t5'].update(K=8, max_wait_s=40)
(BASE / 'config.json').write_text(json.dumps(CFG, indent=1))
print(f'BASE={BASE} | Postgres: {PG_MODE} | QUICK={QUICK} | RUN={[k for k, v in RUN.items() if v]}')
''')

md("## A2. Môi trường (JDK 21, Postgres, thư viện Python)")
code('''
def sh(cmd, check=True, quiet=False, timeout=None):
    r = subprocess.run(cmd, shell=True, text=True, capture_output=True, executable='/bin/bash', timeout=timeout)
    out = (r.stdout + r.stderr).strip()
    if out and not quiet: print(out[-2500:])
    if check and r.returncode: raise RuntimeError(f'LỖI: {cmd}\\n{out[-1500:]}')
    return out

print(sh("nproc; free -g | sed -n '1,2p'", quiet=True))
sh(f'{sys.executable} -m pip install -q requests pandas matplotlib numpy', quiet=True, timeout=900)
if IS_KAGGLE:      # Kaggle: cài JDK/Postgres bằng apt
    sh('apt-get update -qq', check=False, quiet=True)
    sh('DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openjdk-21-jdk-headless postgresql postgresql-contrib git curl', check=False, quiet=True, timeout=1200)
if '"21' not in sh('java -version 2>&1 | head -1', check=False, quiet=True):    # cần JDK 21 -> tải Temurin
    jdk = BASE / 'jdk21'
    if not (jdk / 'bin' / 'java').exists():
        jdk.mkdir(exist_ok=True)
        sh(f"curl -sL 'https://api.adoptium.net/v3/binary/latest/21/ga/linux/x64/jdk/hotspot/normal/eclipse' -o {BASE}/jdk21.tgz && tar -xzf {BASE}/jdk21.tgz -C {jdk} --strip-components=1", timeout=900)
    os.environ['JAVA_HOME'] = str(jdk); os.environ['PATH'] = f'{jdk}/bin:' + os.environ['PATH']
print(sh('java -version 2>&1 | head -1', quiet=True))
if PG_MODE == 'local':   # Postgres cài sẵn: auth trust
    import re
    sh('service postgresql start || pg_ctlcluster $(ls /etc/postgresql | tail -1) main start', check=False, quiet=True); time.sleep(4)
    ver = sorted(os.listdir('/etc/postgresql'))[-1]
    hba = f'/etc/postgresql/{ver}/main/pg_hba.conf'
    txt = open(hba).read()
    new = re.sub(r'(?m)^(local|host|hostssl|hostnossl)\\b(.*?)\\s+(peer|md5|scram-sha-256|password)\\s*$', r'\\1\\2 trust', txt)
    if new != txt: open(hba, 'w').write(new); sh('service postgresql reload', check=False, quiet=True); time.sleep(2)
    for k, v in CFG['pg']['settings'].items():
        subprocess.run(['psql', '-h', 'localhost', '-U', 'postgres', '-qAtc', f"ALTER SYSTEM SET {k} = '{v}'"], check=True)
    sh('service postgresql restart', check=False, quiet=True); time.sleep(5)
''')

md("## A3. Thư viện đo và báo cáo (`harness/`)")
writefile("lib.py")
writefile("report.py")

md("## A4. Chọn commit và build\n\nChỉ nhận commit nằm trên `origin/main`. Commit được checkout vào worktree riêng và build jar (bỏ qua test; test đã chạy trong CI). T3 dùng thêm `gateway/limits.conf` của chính commit đó.")
code('''
import importlib, lib, report
importlib.reload(lib); lib.load_cfg()
assert CFG['commit'], 'Hãy nhập COMMIT ở Bước A1'
VER = lib.resolve_commit(CFG['commit'])
print(f"{VER['short']}  {VER['date']}  {VER['author']}  {VER['subject']}")
lib.build(VER['sha'])
lib.start_pg()
''')

md("""
# PHẦN B — Các test
Mỗi ô chạy một test, ghi log `[Tn] PASS/FAIL/INFO <kiểm tra> — chi tiết`, rồi hiện bảng và biểu đồ ở Phần C. `INFO` = quan sát hành vi thật của API, không làm fail.
""")
md("""
## T1 — PUT 409: chiến lược retry trên diagram nóng

`N` editor cùng sửa 1 diagram (3/4 qua link edit, 1/4 là owner). Mỗi lần sửa = `GET` → nghĩ ~150 ms → `PUT` kèm `version`, và **thêm 1 node mang marker riêng** vào `data`. Nhờ vậy dữ liệu cuối phải **chứa đúng tập marker đã được 200**: thiếu marker = *mất cập nhật*, thừa = ghi ma.

| Chiến lược | Khi gặp 409 |
|---|---|
| `none` | bỏ lần sửa này (người dùng phải sửa lại) |
| `immediate` | `GET` lại và `PUT` lại ngay, tối đa 6 lần |
| `expo` | ngủ `U(0, min(1 s, 50 ms · 2^k))` (full jitter) rồi `GET` + `PUT` lại, tối đa 6 lần |

Chỉ số: tỉ lệ lần sửa lưu được, số lần thử, p95 thời gian lưu, **khuếch đại** (request / lần lưu thành công; request thừa so với `2 × số lần sửa`), và kiểm tra toàn vẹn (mất cập nhật, `version` tăng đúng 1 lần mỗi 2xx).
""")
code('''
if RUN['T1']:
    lib.fresh_app('main')
    t1_ok = lib.run_t1()
    print('T1:', 'PASS' if t1_ok else 'FAIL')
''')
md("""
## T2 — Idempotency của `POST /versions` và `restore` khi thử lại

Kịch bản (mất response = server đã áp dụng, client không thấy kết quả):

* **A** — retry mù `POST /versions`, có và không kèm `version`.
* **B** — mẫu an toàn: ghi chú mang **token do client sinh**; khi không rõ kết quả, `GET /versions`, tìm token rồi mới quyết định gửi lại. Cả khi 6 client chạy cùng lúc.
* **C** — retry mù `restore`, có và không có người khác sửa chen giữa hai lần gọi.
* **D** — restore an toàn: ghi `(version, data)` trước; khi không rõ kết quả, `GET` lại: `version` y nguyên → chưa áp dụng, gửi lại; `version`+1 và `data` = snapshot → đã áp dụng; còn lại → dừng, báo người dùng.
* **E** — snapshot bất biến sau mọi thao tác trên.
""")
code('''
if RUN['T2']:
    if 'main' not in lib.APPS: lib.fresh_app('main')
    t2_ok = lib.run_t2()
    print('T2:', 'PASS' if t2_ok else 'FAIL')
''')
md("""
## T3 — Replica chết và rolling update sau Nginx

Ba replica sau Nginx (dùng `gateway/limits.conf` của chính commit, đổi DNS Docker thành cổng loopback), một Postgres dùng chung. Trong lúc tải:

1. `kill -9` một replica (request đang xử lý bị đứt).
2. Thêm replica thay thế.
3. **Rolling update**: với mỗi replica cũ, thêm replica mới → rút replica cũ khỏi upstream → reload Nginx → `SIGTERM` (graceful) replica cũ.

Tải: `GET` có ≤1 retry; `PUT` có version theo hai cách (**safe**: mơ hồ thì đọc lại rồi mới quyết định; **naive**: gửi lại y hệt); `POST /versions` theo hai cách tương tự. Sau cùng đối chiếu server: ghi nào đã áp dụng, ghi nào client tưởng thất bại, có áp dụng đôi không.
Nginx tự thử lại GET/PUT sang replica khác (idempotent) nhưng không thử lại POST sau khi đã gửi.
""")
code('''
if RUN['T3']:
    t3_ok = lib.run_t3()
    print('T3:', 'PASS' if t3_ok else 'FAIL')
else:
    print('Bỏ qua T3')
''')
md("""
## T4 — Refresh token: thử lại sau khi mất response

Refresh xoay token: token cũ bị thu hồi ngay khi server xử lý. Nếu response bị mất, client **không còn** token mới, và thử lại bằng token cũ sẽ nhận 401. Cách đúng là đăng nhập lại.
Cũng đo: 8 luồng cùng refresh một token (nhiều tab) và mẫu *single-flight* phía client.
""")
code('''
if RUN['T4']:
    if 'main' not in lib.APPS: lib.fresh_app('main')
    t4_ok = lib.run_t4()
    print('T4:', 'PASS' if t4_ok else 'FAIL')
''')
md("""
## T5 — 429 và 503 với `Retry-After`

App chạy riêng với bulkhead BCrypt **1 slot** (chờ tối đa 200 ms) và giới hạn đăng nhập theo email mặc định (10 lần / 60 s); giới hạn theo IP được nâng lên để không che hai cơ chế cần đo.

* **429**: một email vượt giới hạn; *dập* (gửi liên tục) vs *tuân theo* (`Retry-After` + jitter). Đo số request gửi đi, số 429 và thời gian hồi phục.
* **503**: 16 client đăng nhập cùng lúc làm đầy bulkhead; dập liên tục vs tuân theo `Retry-After` (nhân jitter 1–2×). Dập 503 còn tiêu hao hạn mức theo email nên có thể đẻ thêm 429.
""")
code('''
if RUN['T5']:
    t5_ok = lib.run_t5()
    print('T5:', 'PASS' if t5_ok else 'FAIL')
''')

md("# PHẦN C — Báo cáo")
md("## C1. Cổng tổng kết")
code('''
import pandas as pd
pd.set_option('display.width', 240, 'display.max_rows', 300, 'display.max_colwidth', 150)
recs = report.load(lib.stamp())
g = report.gates(recs)
display(g)
v = report.verdict(recs)
display(v.to_frame('kết quả'))
print('TỔNG:', 'PASS' if (v == 'PASS').all() and len(v) else 'FAIL', '| commit', VER['short'], '| QUICK =', QUICK)
''')
md("## C2. T1 — retry khi 409")
code('''
display(report.t1_table(recs))
report.fig_t1(recs)
''')
md("## C3. T2 — idempotency của versions / restore")
code('''
display(report.rows(recs, 'T2'))
report.fig_t2(recs)
''')
md("## C4. T3 — kill replica / rolling update")
code('''
display(report.rows(recs, 'T3'))
report.fig_t3(recs)
''')
md("## C5. T4 — refresh token")
code('''
display(report.rows(recs, 'T4'))
report.fig_t4(recs)
''')
md("## C6. T5 — 429 / 503 và Retry-After")
code('''
display(report.t5_table(recs))
report.fig_t5(recs)
''')
md("## C7. Lưu kết quả\n\nKaggle xóa `/kaggle/working` khi hết phiên: dùng **Save Version → Save & Run All** hoặc tải file zip.")
code('''
g.to_csv(BASE / 'results' / 'retry_gates.csv', index=False)
(BASE / 'results' / 'commit.json').write_text(json.dumps(VER, indent=1, ensure_ascii=False))
shutil.make_archive(str(BASE / 'retry_results'), 'zip', BASE / 'results')
print('Đã lưu:', BASE / 'retry_results.zip')
lib.stop_all(); lib.stop_pg()
''')

nb = {"cells": cells, "nbformat": 4, "nbformat_minor": 4,
      "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                   "language_info": {"name": "python"}}}
OUT.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n")
print(f"{OUT}: {len(cells)} o ({sum(c['cell_type'] == 'code' for c in cells)} code)")
