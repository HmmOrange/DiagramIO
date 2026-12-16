"""Dung notebooks/diagramio-cache.ipynb tu cacheperf/lib.py + cacheperf/report.py + cacheperf/k6/cache_read.js + cac o ben duoi.

  python notebooks/tools/build_cache_notebook.py

Sua logic do/ve/kiem thu thi sua cacheperf/*.py (chay thu duoc o may), roi chay lai script nay.
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "diagramio-cache.ipynb"
cells = []


def lines(text):
    parts = text.strip("\n").split("\n")
    return [p + "\n" for p in parts[:-1]] + [parts[-1]]


def md(t):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": lines(t)})


def code(t):
    cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": lines(t)})


def writefile(name):
    body = (ROOT / "cacheperf" / name).read_text().rstrip("\n")
    code(f"%%writefile harness/{name}\n{body}")


md("""
# DiagramIO — Cache sơ đồ (ADR-006): đo ablation, kiểm đúng, bảo mật và chịu lỗi

Notebook này kiểm chứng cache của `GET /api/v1/diagrams/{id}` với **bốn chế độ** chọn bằng cờ
`APP_FEATURES_CACHE_MODE` = `off` | `caffeine` | `redis` | `tiered` (ADR-006, ADR-016).
Cờ là biến môi trường nên **chỉ build một commit của `main`, một jar**, cả bốn chế độ chạy trên cùng jar đó.

| Phần | Câu hỏi | Cách trả lời |
|---|---|---|
| 1. Hiệu năng | Chế độ nào nhanh hơn, ở số instance nào, kịch bản nào? | Kịch bản **Z** (đọc Zipf s=1), **U** (đọc đều), **W** (Zipf + 10 % PUT dùng trường `version`); `1` và `3` instance; 2 lượt ABBA; rps, p50/p95, hit ratio, SQL ms/request, CPU app/request |
| 2. Đúng | Có đọc phải dữ liệu cũ khi cache đang nóng không? | 2 instance. Sau PUT / restore / delete / make-private ở instance A, **lần đọc kế tiếp** ở instance B phải thấy ngay, đúng mã 200/404/403/401 |
| 3. Bảo mật | Cache nóng có làm lộ dữ liệu hoặc bỏ qua phân quyền không? | Làm nóng cache rồi gọi: anonymous, người lạ, token đã thu hồi, token VIEW gọi PUT, token của P mở Q. Mong đợi 401/403/404 và thân phản hồi không chứa dữ liệu |
| 4. Chịu lỗi | Redis chết hoặc chậm thì sao? | `docker stop` / `docker pause` Redis giữa lúc tải (`redis`, `tiered`): không 5xx, độ trễ về mức đọc CSDL trong cửa sổ bypass, tự hồi phục; có ô thử chính sách retry của client |

**Cổng đạt/trượt (gate).** Trượt nếu có **bất kỳ** 5xx / lỗi kết nối, **đọc dữ liệu cũ (stale)** hoặc **rò dữ liệu** trong thân phản hồi bị từ chối.
Số liệu hiệu năng không có cổng đạt/trượt: nó chỉ để quyết định có nên giữ cache hay không (ADR-006 kết luận tạm: giữ `mode=off` mặc định).

**Điều kiện đo.** Postgres, Redis, các instance app và máy đo cùng chạy trên một máy, nên số tuyệt đối chỉ so sánh **tương đối** giữa các chế độ trong cùng lần chạy.
Nhiều instance = nhiều tiến trình `java -jar` ở các cổng khác nhau, **client chia tải vòng tròn (round-robin) phía máy đo** (không qua nginx của `gateway/`, để không thêm một thành phần vào phép đo).
Ranh giới này nghĩa là instance không bị giới hạn CPU riêng như `cpus: 1.0` trong compose của ADR-006; so sánh với số trong ADR chỉ mang tính hướng.
""")

md("## 1. Cấu hình (nhập commit ở đây)")
code('''
import os, sys, json, pathlib, shutil, subprocess, time

# ===================== NHẬP COMMIT =====================
COMMIT       = os.environ.get('CACHE_COMMIT', 'origin/main')   # một commit duy nhất (HEAD của main); phải là tổ tiên của origin/main
REQUIRE_MAIN = True       # chỉ nhận commit là tổ tiên của origin/main. False chỉ để thử.
QUICK        = os.environ.get('CACHE_QUICK', '0') == '1'      # True = chạy thử nhanh (ít kịch bản, ngắn). Số liệu KHÔNG dùng để kết luận.
REPO_URL     = os.environ.get('CACHE_REPO_URL', 'https://github.com/HmmOrange/DiagramIO.git')   # hoặc đường dẫn repo local
# =======================================================

IS_KAGGLE = pathlib.Path('/kaggle').exists()
BASE = pathlib.Path('/kaggle/working/cacheperf') if IS_KAGGLE else pathlib.Path(os.environ.get('CACHE_WORK', pathlib.Path.cwd() / 'cacheperf_work'))
os.environ['BENCH_BASE'] = str(BASE)
for d in ['results', 'work']:
    (BASE / d).mkdir(parents=True, exist_ok=True)
pathlib.Path('harness').mkdir(exist_ok=True)
sys.path.insert(0, os.path.abspath('harness'))

docker_ok = subprocess.run('docker info', shell=True, capture_output=True).returncode == 0
PG_MODE = 'docker' if docker_ok else 'local'            # local: Postgres cài bằng apt (Kaggle)
REDIS_MODE = 'docker' if docker_ok else 'local'         # local: redis-server cài bằng apt

CFG = {
    'repo_url': REPO_URL, 'require_main': REQUIRE_MAIN,
    'commits': {'main': COMMIT},
    'app': {'base_port': 28080, 'mgmt_base_port': 29080, 'java_opts': ['-Xms512m', '-Xmx1g']},   # cố định cho cả bốn chế độ
    'pg': {'mode': PG_MODE, 'port': 55433 if PG_MODE == 'docker' else 5432, 'user': 'postgres', 'password': 'postgres', 'db': 'diagramio',
           'settings': {'shared_preload_libraries': 'pg_stat_statements', 'shared_buffers': '512MB',
                        'track_io_timing': 'on', 'max_connections': '200'}},
    'redis': {'mode': REDIS_MODE, 'port': 56379, 'cpus': None},     # cpus=1.0 để giống compose của ADR-006 (chỉ khi docker)
    # APP_FEATURES_CACHE_MAXSIZE (mỗi instance), maxmemory của Redis, APP_FEATURES_CACHE_TTL, APP_CACHE_REDIS_TIMEOUT
    'cache': {'caffeine_maxsize': '64MB', 'redis_maxmemory': '256mb', 'ttl': '1h', 'redis_timeout': '500ms'},
    # ~345 MB JSON như ADR-006: 60 % 20 KB, 30 % 150 KB, 10 % 800 KB
    'seed': {'users': 5, 'diagrams': 2500, 'kb': [20, 150, 800]},
    'load': {'conc': 16, 'warmup_s': 10, 'duration_s': 20, 'threads_per_proc': 4, 'zipf_s': 1.0, 'put_ratio': 0.1},
    'perf': {'modes': ['off', 'caffeine', 'redis', 'tiered'], 'ninsts': [1, 3], 'kinds': ['Z', 'U', 'W'], 'reps': 2},
    'resil': {'pre_s': 10, 'fault_s': 20, 'post_s': 25, 'threads': 8, 'prewarm_s': 8, 'pause_timeouts': ['500ms', '100ms']},
}
if QUICK:
    CFG['seed'].update(diagrams=200)                                  # ~27 MB JSON
    CFG['cache'].update(caffeine_maxsize='16MB', redis_maxmemory='24mb')   # vẫn nhỏ hơn tập dữ liệu => có miss/evict
    CFG['load'].update(warmup_s=3, duration_s=6)
    CFG['perf'].update(kinds=['Z', 'W'], reps=1)
    CFG['resil'].update(pre_s=5, fault_s=10, post_s=12, prewarm_s=3, pause_timeouts=['500ms'])
(BASE / 'config.json').write_text(json.dumps(CFG, indent=1))
P = CFG['perf']
n_sess = len(P['modes']) * len(P['ninsts']) * len(P['kinds']) * P['reps']
est = n_sess * (CFG['load']['warmup_s'] + CFG['load']['duration_s'] + 25) / 60
print(f'BASE={BASE} | Postgres: {PG_MODE} | Redis: {REDIS_MODE} | QUICK={QUICK} | {n_sess} phiên đo hiệu năng, ~{est:.0f} phút (chưa tính build/seed/phần 2-4)')
''')

md("## 2. Môi trường")
code('''
def sh(cmd, check=True, quiet=False, timeout=None):
    r = subprocess.run(cmd, shell=True, text=True, capture_output=True, executable='/bin/bash', timeout=timeout)
    out = (r.stdout + r.stderr).strip()
    if out and not quiet: print(out[-2500:])
    if check and r.returncode: raise RuntimeError(f'LỖI: {cmd}\\n{out[-1500:]}')
    return out

print(sh("nproc; free -g | sed -n '1,2p'", quiet=True))
sh(f'{sys.executable} -m pip install -q requests pandas matplotlib psutil numpy jinja2', quiet=True, timeout=900)
if IS_KAGGLE:      # Kaggle: cài JDK/Postgres/Redis bằng apt
    sh('apt-get update -qq', check=False, quiet=True)
    sh('DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openjdk-21-jdk-headless postgresql postgresql-contrib redis-server git curl', check=False, quiet=True, timeout=1200)
if '"21' not in sh('java -version 2>&1 | head -1', check=False, quiet=True):    # cần JDK 21 -> tải Temurin
    jdk = BASE / 'jdk21'
    if not (jdk / 'bin' / 'java').exists():
        jdk.mkdir(exist_ok=True)
        sh(f"curl -sL 'https://api.adoptium.net/v3/binary/latest/21/ga/linux/x64/jdk/hotspot/normal/eclipse' -o {BASE}/jdk21.tgz && tar -xzf {BASE}/jdk21.tgz -C {jdk} --strip-components=1", timeout=900)
    os.environ['JAVA_HOME'] = str(jdk); os.environ['PATH'] = f'{jdk}/bin:' + os.environ['PATH']
print(sh('java -version 2>&1 | head -1', quiet=True))
if REDIS_MODE == 'docker':
    sh('docker pull -q redis:7.4-alpine', check=False, quiet=True, timeout=600)
    sh('docker pull -q postgres:15-alpine', check=False, quiet=True, timeout=600)
else:
    print(sh('redis-server --version', check=False, quiet=True) or 'CẢNH BÁO: không có redis-server -> chế độ redis/tiered sẽ lỗi')
if PG_MODE == 'local':   # Postgres cài sẵn: auth trust + pg_stat_statements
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

md("## 3. Thư viện đo, kiểm thử và vẽ (`harness/lib.py`, `harness/report.py`, `harness/k6/cache_read.js`)")
writefile("lib.py")
writefile("report.py")
_k6js = (ROOT / "cacheperf" / "k6" / "cache_read.js").read_text().rstrip("\n")
code("import pathlib; pathlib.Path('harness/k6').mkdir(parents=True, exist_ok=True)")
code(f"%%writefile harness/k6/cache_read.js\n{_k6js}")

md("""
## 4. Chọn commit và build

Chỉ nhận commit **nằm trên `origin/main`** (đặt `REQUIRE_MAIN = False` ở Bước 1 nếu chỉ muốn thử trên nhánh khác). Mặc định `COMMIT = 'origin/main'`, tức HEAD của `main`, là commit đã có đủ bốn chế độ cache.
Commit được checkout vào worktree riêng và build **một** jar (bỏ qua test; test của commit đã chạy trong CI). Cả bốn chế độ dùng lại jar này (ADR-016: đổi chế độ bằng biến môi trường, không đổi code).
""")
code('''
import importlib, lib, report
importlib.reload(lib); lib.load_cfg()
assert CFG['commits']['main'], 'Hãy nhập COMMIT ở Bước 1'
VERS = {lab: lib.resolve_commit(lab, ref) for lab, ref in CFG['commits'].items()}
V = VERS['main']
print(f"{V['short']}  {V['date']}  {V['author']:>12s}  {V['subject']}")
print('Lịch sử gần nhất:'); print(lib.git('log', '--oneline', '-5', V['sha']))
lib.build('main', V['sha'])
''')

md("""
## 5. Khởi động Postgres, seed dữ liệu, kiểm tra cờ đã có hiệu lực

Seed **xác định** (UUID và nội dung sinh từ `md5`, không dùng `random()`): 60 % sơ đồ 20 KB, 30 % 150 KB, 10 % 800 KB, tất cả thuộc một user. Lược đồ do chính Flyway của commit tạo.
Mỗi phiên đo bắt đầu bằng DB **reset từ template**, Redis **tạo mới (rỗng)** và các instance **khởi động lại**, nên cache luôn lạnh lúc bắt đầu và mọi chế độ có điểm xuất phát giống nhau.

Ô cuối kiểm tra cờ **thật sự bật**: mỗi chế độ khởi động một instance, ghi một sơ đồ, đọc lại hai lần và đọc metric `cache_gets_total`. Nếu `caffeine/redis/tiered` mà không thấy lượt hỏi cache nào thì số đo sau đó vô nghĩa.
""")
code('''
lib.start_pg()
tpl = lib.seed_template()
import pandas as pd, re
pd.set_option('display.max_colwidth', 120, 'display.width', 200)
rows = []
for mode in lib.MODES:
    lib.reset_db(tpl)
    rd = None
    if mode in ('redis', 'tiered'):
        rd = lib.Redis(); rd.start()
    insts = lib.start_apps(mode, 1, BASE / 'results' / 'flagcheck', rd.url if rd else None)
    try:
        did = lib.seed_ids()[0]
        tok = lib.login(1)
        s = [lib.Client().request('GET', insts[0]['api'] + f'/diagrams/{did}', lib._hdr(tok))[0] for _ in range(3)]
        hs = lib.hit_stats(mode, lib.cache_counters(insts))
        flags = [l for l in insts[0]['log'].read_text().splitlines() if 'cache' in l.lower() and 'mode' in l.lower()][:1]
        rows.append({'mode': mode, 'GET status': s, 'lượt hỏi cache': hs['asks'], 'lượt trúng': hs['hits'], 'log': (re.search(r'"cache\\.mode":"\\w+"', flags[0]).group(0) if flags and re.search(r'"cache\\.mode":"\\w+"', flags[0]) else '')})
    finally:
        lib.stop_apps(insts)
        if rd: rd.rm()
flag = pd.DataFrame(rows); display(flag)
flag_bad = flag[(flag['mode'] != 'off') & (flag['lượt hỏi cache'] <= 0)]
print('✓ Cả ba chế độ cache đều có lượt hỏi cache' if flag_bad.empty else f"✗ Chế độ {list(flag_bad['mode'])} không thấy metric cache: kiểm tra cờ/metric trước khi đọc kết quả")
''')

md("""
## 6. Phần 1: Chạy đo hiệu năng

Mỗi **phiên** = `(lượt, chế độ, số instance, kịch bản)`: reset DB → (tạo Redis mới) → bật N instance → làm nóng JVM → **warm-up của chính kịch bản** → đo. Một phép đo là tải **vòng kín** từ `conc` luồng.
**Thứ tự ABBA**: lượt 1 chạy `off, caffeine, redis, tiered`, lượt 2 chạy ngược lại, để thứ tự và nhiệt độ máy không thiên vị một chế độ.
Kịch bản **W**: mỗi vòng là một `GET`; 10 % vòng có thêm một `PUT` lên cùng sơ đồ, gửi đúng `version` vừa đọc. `409 Conflict` (hai luồng sửa cùng sơ đồ nóng) là hành vi đúng của khóa lạc quan, không tính là lỗi, nhưng được đếm riêng.
Mỗi dòng log: rps, p50/p95 của GET, hit ratio, số 5xx; `CLIENT-BOUND` = máy đo bão hòa. Chạy lại được sau khi bị ngắt (phép đo nào đã có kết quả thì bỏ qua).
""")
code('''
t0 = time.time()
lib.run_all(P['modes'], P['ninsts'], P['kinds'], P['reps'])
print(f'Xong sau {(time.time() - t0) / 60:.1f} phút')
''')

md("""
### 6b. (Tùy chọn) Đối chiếu tải đóng với tải mở (k6)

Tải đóng che *coordinated omission*: khi server chậm, client tự gửi ít đi. Ô này lấy rps của tải đóng làm mốc, rồi để **k6 `constant-arrival-rate`** gửi ở 0,5×, 1×, 1,5× mốc đó trên kịch bản Z.
`dropped` > 0 nghĩa là server không theo kịp tốc độ yêu cầu. Cần `k6` trong `PATH` (hoặc `K6_BIN`) hoặc image `grafana/k6` (chạy qua docker `--network host`); không có thì ô này bỏ qua.
""")
code('''
if not lib.k6_cmd()[0]:
    print('Không có k6 → bỏ qua Bước 6b.')
else:
    k6rows = []
    for mode in ['off', 'redis'] if QUICK else P['modes']:
        k6rows += lib.run_k6_session(mode, 1, 'Z')
    k6df = pd.DataFrame(k6rows)
    display(k6df[['mode', 'engine', 'rate', 'rps', 'p50', 'p95', 'p99', 'dropped', 'errors']].round(1))
''')

md("## 7. Nạp kết quả và kiểm tra tính hợp lệ")
code('''
df = report.load(stamp=lib.stamp())      # chỉ lấy kết quả đúng commit + cấu hình hiện tại
print(df.shape, '| chế độ:', sorted(df['mode'].unique()))
VALID = report.validity(df)
''')

md("""
## 8. Biểu đồ hiệu năng

Cột = trung vị các lượt lặp, thanh sai số = min–max. **Hit ratio** theo ADR-006 mục 10: `caffeine` = hit tầng local; `redis` = hit tầng Redis; `tiered` = (hit local + hit Redis) chia cho số lượt hỏi tầng local.
Chế độ `off` không có hit ratio.
""")
code("report.fig_perf(df, P['ninsts'], P['kinds'])")
code("report.fig_cost(df, P['ninsts'], P['kinds'])")

md("## 9. Bảng tổng kết hiệu năng (so với `off` cùng số instance và kịch bản)")
code('''
tab = report.summary(df)
fm = {c: '{:.1f}' for c in ['rps', 'rps vs off %', 'p50 (ms)', 'p95 (ms)', 'p95 vs off %', 'SQL vs off %', 'CPU app ms/req', 'CPU Redis ms/req']}
fm.update({'hit ratio': '{:.2f}', 'SQL ms/req': '{:.2f}'})
display(tab.style.format(fm, na_rep='–').background_gradient(subset=['rps vs off %'], cmap='RdYlGn', vmin=-40, vmax=40))
''')
md("""
> Cách đọc (so với ADR-006): cache chỉ có lợi khi PostgreSQL là nút cổ chai **và** hit ratio đủ cao; một cache quá nhỏ (hit thấp) hoặc 1 instance (app là nút cổ chai) có thể **chậm hơn** `off`.
> Nhiễu giữa các lượt khoảng ±10–15 %: chỉ các chênh lệch lớn hơn mới có ý nghĩa. Dữ liệu seed nén tốt hơn dữ liệu thật trong PostgreSQL ít hay nhiều tùy loại chuỗi, nên lợi ích của cache có thể bị đánh giá thấp hoặc cao so với thực tế.
""")

md("""
## 10. Phần 2: Đúng khi cache đang nóng (2 instance)

Với từng chế độ: khởi động **2 instance** dùng chung DB (và chung Redis nếu có). Mỗi tình huống đều làm nóng cache **ở cả hai instance** rồi thay đổi qua instance A và đọc ở instance B **ngay lần đọc kế tiếp**:

1. `PUT` ở A → `GET` ở B thấy dữ liệu và `version` mới; `PUT` với `version` cũ → `409` và dữ liệu lưu không đổi.
2. `restore` ở B → `GET` ở A thấy dữ liệu của snapshot.
3. *make-private* ở A (sơ đồ công khai đang nóng) → anonymous ở B `401`, người lạ `403`, chủ sở hữu `200`.
4. `DELETE` ở A → `GET` ở B `404` cho mọi người gọi (kể cả token chia sẻ cũ), `/shares/{token}` `404`.

Thân phản hồi bị từ chối phải **không** chứa dữ liệu của sơ đồ (mọi lỗi `leak=True` là trượt).
""")
code('''
AUTHZ = {}
for mode in lib.MODES:
    t0 = time.time()
    AUTHZ[mode] = lib.run_authz_session(mode, which=('correctness', 'security'))
    c = AUTHZ[mode]
    nf = sum(not r['pass'] for r in c['correctness'] + c['security'])
    log = f"{mode:8s}: correctness {sum(r['pass'] for r in c['correctness'])}/{len(c['correctness'])}, security {sum(r['pass'] for r in c['security'])}/{len(c['security'])}, " \\
          f"lượt hỏi cache {c['cache_counters']['asks']:.0f}, trúng {c['cache_counters']['hits']:.0f}, {time.time() - t0:.0f}s"
    print(log)
''')
code('''
res_c = report.authz_gate('Đúng (correctness)', {m: AUTHZ[m]['correctness'] for m in AUTHZ})
display(res_c[0].style.map(lambda v: 'background-color:#fbb' if v == 'TRƯỢT' else 'background-color:#cfc'))
''')

md("""
## 11. Phần 3: Bảo mật khi cache đang nóng

Cache được làm nóng bằng mọi đường hợp lệ (chủ sở hữu và token chia sẻ hợp lệ đọc sơ đồ P và Q nhiều lần, ở cả hai instance), **rồi mới** tấn công. Điểm cần chứng minh là kiểm quyền (ADR-006 mục 2) đứng **trước** lượt đọc cache:

| Tình huống | Mong đợi |
|---|---|
| anonymous `GET` sơ đồ riêng tư | 401 |
| người lạ (đã đăng nhập) `GET` / `PUT` / `DELETE` | 403 |
| token đã thu hồi (đã đọc được trước đó, cache nóng) | không 200 (401/403/404); `/api/v1/shares/{token}` → 404 |
| token VIEW gọi `PUT` / `DELETE` / tạo version / liệt kê và tạo share | 403 |
| token của sơ đồ P mở sơ đồ Q | không 200 |
| sơ đồ không tồn tại | 404 |
| sau mọi cuộc tấn công | chủ sở hữu vẫn đọc P đúng, version không đổi |

Ca cuối cùng và ca "token view hợp lệ vẫn đọc được" là **đối chứng dương**, để chắc rằng kết quả không phải do hệ thống chặn nhầm tất cả.
""")
code('''
res_s = report.authz_gate('Bảo mật (security)', {m: AUTHZ[m]['security'] for m in AUTHZ})
display(res_s[0].style.map(lambda v: 'background-color:#fbb' if v == 'TRƯỢT' else 'background-color:#cfc'))
''')

md("""
## 12. Phần 4: Chịu lỗi khi Redis chết hoặc chậm

Tải Z nhẹ (8 luồng, 2 instance, cache nóng trước khi gây lỗi). Một lần chạy gồm 3 pha: *trước* (bình thường) → *sự cố* → *sau* (bật lại). Ba loại sự cố:

- **`stop`**: `docker stop` Redis rồi `docker start` lại. Kết nối bị từ chối ngay (ADR-006 mục 6: Lettuce từ chối lệnh, bỏ qua Redis 5 s rồi thử lại). Redis mới khởi động là **rỗng** (không lưu đĩa).
- **`pause`**: `docker pause` Redis (nhận kết nối nhưng không trả lời) → mô phỏng Redis rất chậm. Mỗi lệnh phải chờ hết `APP_CACHE_REDIS_TIMEOUT` (500 ms, và 100 ms ở chế độ đầy đủ) rồi mới đọc CSDL.
  Không có `tc`/netem nên không đo được "chậm nhưng có trả lời".
- **`none`** ở `mode=off`: mức đọc CSDL thuần để làm mốc (`p95 off`).

Cổng cho `stop`: không 5xx; p95 trong sự cố (sau cửa sổ bypass 5 s) ≤ max(2×p95 off, p95 off + 50 ms); p95 về mức trước sự cố trong 15 s sau khi bật lại; có lượt hit Redis sau khi bật.
Cổng cho `pause`: không 5xx; độ trễ tối đa < timeout + 1500 ms; Redis được dùng lại sau `unpause`. Các ngưỡng này là heuristic, không phải SLO của ADR.
""")
code('''
RES = []
off = lib.run_resilience('off', 'none', retry=True)
dfo = report.to_df(off)
OFF_P95 = float(dfo[dfo['status'] == 200]['ms'].quantile(.95))
RES.append((off, report.analyze(off, OFF_P95)))
print(f"mốc CSDL thuần (mode=off): p95 = {OFF_P95:.1f} ms, {len(dfo)} request")
for mode in ['redis', 'tiered']:
    r = lib.run_resilience(mode, 'stop', retry=True)
    RES.append((r, report.analyze(r, OFF_P95)))
    for to in CFG['resil']['pause_timeouts']:
        r = lib.run_resilience(mode, 'pause', retry=True, timeout=to)
        RES.append((r, report.analyze(r, OFF_P95, timeout_ms=int(to.replace('ms', '')))))
rt = pd.DataFrame([a for _, a in RES])
display(rt.round(1).T)
''')
code('''
report.fig_resilience([r for r, a in RES if r['fault'] == 'stop' or r['mode'] == 'off'],
                      title='Redis dừng rồi bật lại giữa lúc tải: độ trễ GET theo giây')
report.fig_resilience([r for r, a in RES if r['fault'] == 'pause'], title='Redis treo (docker pause) rồi mở lại: độ trễ GET theo giây')
''')

md("""
### 12b. Chính sách retry của client

Chính sách trong `lib.retrying_get`: chỉ **`GET`** (idempotent) được thử lại, **tối đa 1 lần**, sau **20–120 ms jitter**, khi lỗi kết nối hoặc 5xx. `PUT`/`POST`/`DELETE` không bao giờ được thử lại tự động (không idempotent; `PUT` còn có `409` có nghĩa).
Tải ở Bước 12 luôn bật chính sách này nhưng ghi lại *lần gọi đầu có lỗi hay không*, nên một lần chạy cho biết **cả hai** kết quả: số lỗi nếu không có retry (`5xx/lỗi lần 1`) và số lỗi còn lại sau retry (`lỗi sau retry`).
Cache là fail-open (ADR-006 mục 6): Redis hỏng chỉ làm lượt đọc đó đi CSDL, nên **mong đợi không cần retry** (`5xx/lỗi lần 1` = 0). Nếu cột này khác 0 ở một dòng, retry là cần và nó đã che được bao nhiêu lỗi.
""")
code('''
tr = rt[['mode', 'fault', 'timeout', 'requests', '5xx/lỗi lần 1', 'retry đã dùng', 'lỗi sau retry']].copy()
tr['kết luận'] = tr.apply(lambda r: 'không cần retry' if r['5xx/lỗi lần 1'] == 0 else
                          (f"cần retry: che {r['5xx/lỗi lần 1'] - r['lỗi sau retry']}/{r['5xx/lỗi lần 1']} lỗi" if r['lỗi sau retry'] < r['5xx/lỗi lần 1'] else 'retry không đủ'), axis=1)
display(tr)
''')

md("## 13. Cổng đạt/trượt")
code('''
GATES = []
GATES.append(('Hiệu năng: không có 5xx / lỗi kết nối trong mọi phép đo', VALID['s5xx'] == 0, f"{VALID['s5xx']} lỗi"))
GATES.append(('Cờ cache có hiệu lực ở cả ba chế độ (có lượt hỏi cache)', flag_bad.empty, ''))
GATES.append(('Đúng: không đọc dữ liệu cũ, đúng mã trạng thái (cả 4 chế độ)', res_c[1]['fail'] == 0, f"{res_c[1]['fail']}/{res_c[1]['total']} trượt"))
GATES.append(('Bảo mật: đúng mã 401/403/404', res_s[1]['fail'] == 0, f"{res_s[1]['fail']}/{res_s[1]['total']} trượt"))
GATES.append(('Bảo mật: không rò dữ liệu trong thân phản hồi bị từ chối', res_c[1]['leak'] + res_s[1]['leak'] == 0, f"{res_c[1]['leak'] + res_s[1]['leak']} rò"))
for r, a in RES:
    if r['mode'] == 'off':
        continue
    for name, ok in report.resil_gates(a, int(r['timeout'].replace('ms', ''))):
        GATES.append((f"Chịu lỗi {r['mode']}/{r['fault']}/{r['timeout']}: {name}", ok, ''))
g = pd.DataFrame(GATES, columns=['cổng', 'đạt', 'ghi chú'])
display(g.style.map(lambda v: 'background-color:#fbb' if v is False else ('background-color:#cfc' if v is True else ''), subset=['đạt']))
FAIL = g[~g['đạt']]
print('TỔNG KẾT:', 'ĐẠT mọi cổng ✓' if FAIL.empty else f'TRƯỢT {len(FAIL)}/{len(g)} cổng ✗')
''')

md("""
## 14. Lưu kết quả

Kaggle xóa `/kaggle/working` khi hết phiên: dùng **Save Version → Save & Run All** hoặc tải file zip dưới đây.
""")
code('''
df.to_csv(BASE / 'results' / 'all_measures.csv', index=False)
tab.to_csv(BASE / 'results' / 'summary_perf.csv', index=False)
g.to_csv(BASE / 'results' / 'gates.csv', index=False)
pd.DataFrame(sum([AUTHZ[m]['correctness'] for m in AUTHZ], [])).to_csv(BASE / 'results' / 'correctness.csv', index=False)
pd.DataFrame(sum([AUTHZ[m]['security'] for m in AUTHZ], [])).to_csv(BASE / 'results' / 'security.csv', index=False)
rt.to_csv(BASE / 'results' / 'resilience.csv', index=False)
(BASE / 'results' / 'commits.json').write_text(json.dumps(VERS, indent=1, ensure_ascii=False))
shutil.make_archive(str(BASE / 'cacheperf_results'), 'zip', BASE / 'results')
print('Đã lưu:', BASE / 'cacheperf_results.zip')
lib.stop_pg()
''')

nb = {"cells": cells, "nbformat": 4, "nbformat_minor": 4,
      "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                   "language_info": {"name": "python"}}}
OUT.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n")
print(f"{OUT}: {len(cells)} o ({sum(c['cell_type'] == 'code' for c in cells)} code)")
