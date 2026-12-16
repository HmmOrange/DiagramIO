"""Bo kiem thu bao mat + chiu loi cho cac tinh nang trien khai MOI (Nginx + N replica + cache mode).

Chay duoc o may (Linux + Docker Compose), khong sua src/ hay harness cu. Dung thang docker-compose.yml
(prod) + 1 file override sinh o secmulti_work/: doi cache mode, mo gateway ra loopback, them Redis.
Moi test goi `check(...)` de ghi ket qua; report.py tong hop. "Ro ri" (leak) = HTTP 2xx hoac thay du lieu
bi mat (MARKER) o noi lang le phai tu choi.
"""
import json
import os
import pathlib
import re
import secrets
import subprocess as sp
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import requests

MODES = os.environ.get("SEC_MODES", "off,caffeine,redis,tiered").split(",")
REPLICAS = int(os.environ.get("SEC_REPLICAS", "3"))
QUICK = os.environ.get("SEC_QUICK", "0") == "1"
GATEWAY_PORT = int(os.environ.get("SEC_GATEWAY_PORT", "18090"))
PROJECT = os.environ.get("SEC_PROJECT", "secmulti")
ORIGIN_OK = "http://127.0.0.1:4173"          # CORS allowlist dat trong override
ORIGIN_BAD = "http://evil.example"
PASSWORD = "Sec#Multi12345"
MARKER = "SECRET-MARKER-" + uuid.uuid4().hex[:12]   # nam trong data so do rieng tu: thay no o noi khac = ro ri

# Cau hinh mac dinh cua app (application.yml, ADR-024) va gateway (limits.conf, ADR-001): dung de doi chieu.
CFG = {"window_s": 60, "login_ip": 20, "login_principal": 10, "nginx_rate_per_min": 30, "nginx_burst": 20}
DENIED = {401, 403, 404}

ROOT = pathlib.Path.cwd()
if not (ROOT / "docker-compose.yml").exists():
    ROOT = ROOT.parent
WORK = pathlib.Path(os.environ.get("SEC_WORK", ROOT / "secmulti_work"))
WORK.mkdir(parents=True, exist_ok=True)
URL = f"http://127.0.0.1:{GATEWAY_PORT}"
API = URL + "/api/v1"

RESULTS = []            # [{mode, test, id, name, ok, detail}]
BAD5XX = []             # 5xx / loi ket noi ngoai du kien
INFO = {}               # so lieu phu (bang) theo mode/test
CUR = {"mode": "-", "test": "-"}
DIRECT = []             # URL truc tiep tung replica (Docker bridge) neu host noi toi duoc
_tls = threading.local()
_lock = threading.Lock()


# ------------------------------------------------------------------ ket qua
def check(cid, name, ok, detail=""):
    with _lock:
        RESULTS.append({"mode": CUR["mode"], "test": CUR["test"], "id": cid, "name": name,
                        "ok": bool(ok), "detail": str(detail)[:300]})
    print(("  PASS " if ok else "  FAIL ") + f"[{CUR['mode']}] {cid} {name}" + ("" if ok else f" :: {detail}"), flush=True)
    return ok


def begin(test):
    CUR["test"] = test
    print(f"-- [{CUR['mode']}] {test}", flush=True)


# ------------------------------------------------------------------ HTTP
class Res:
    def __init__(self, status, text="", headers=None, t0=0.0, t1=0.0):
        self.status_code, self.text, self.headers, self.t0, self.t1 = status, text, headers or {}, t0, t1

    def json(self):
        return json.loads(self.text)


def call(method, path, base=None, token=None, share=None, headers=None, ok5xx=(), timeout=20, **kw):
    """Goi API; khong nem ngoai le. status 0 = loi ket noi/timeout (bi tinh la bat thuong tru khi ok5xx co 0)."""
    s = getattr(_tls, "s", None)
    if s is None:
        s = _tls.s = requests.Session()
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    if share:
        h["X-Share-Token"] = share
    url = path if path.startswith("http") else (base or API) + path
    t0 = time.perf_counter()
    try:
        r = s.request(method, url, headers=h, timeout=timeout, allow_redirects=False, **kw)
        out = Res(r.status_code, r.text, r.headers, t0, time.perf_counter())
    except requests.RequestException as e:
        out = Res(0, repr(e), {}, t0, time.perf_counter())
    if (out.status_code >= 500 or out.status_code == 0) and out.status_code not in ok5xx:
        with _lock:
            BAD5XX.append({"mode": CUR["mode"], "test": CUR["test"], "method": method,
                           "path": url.replace(URL, "")[:80], "status": out.status_code, "body": out.text[:120]})
    return out


def must(r, what, ok=(200, 201, 204)):
    if r.status_code not in ok:
        raise RuntimeError(f"{what}: HTTP {r.status_code} {r.text[:200]}")
    return r.json() if r.text else {}


def leaked(r):
    return 200 <= r.status_code < 300 or MARKER in r.text


def is_nginx_429(r):
    """429 do Nginx (limit_req) hay do app (Bucket4j)? Nginx dung $time_iso8601 (+00:00), app dung Instant (Z)."""
    if r.status_code != 429:
        return False
    try:
        return "Z" not in r.json().get("timestamp", "Z")
    except ValueError:
        return False


# ------------------------------------------------------------------ docker compose
def _env():
    f = WORK / "secrets.json"          # giu nguyen giua cac lan chay vi volume Postgres giu mat khau cu
    if f.exists():
        s = json.loads(f.read_text())
    else:
        s = {k: secrets.token_hex(16) for k in ("POSTGRES_PASSWORD", "MIGRATOR_DB_PASSWORD", "APP_DB_PASSWORD")}
        s["JWT_SECRET"] = secrets.token_hex(32)
        f.write_text(json.dumps(s))
        f.chmod(0o600)
    return dict(os.environ, **s, GATEWAY_PORT=f"127.0.0.1:{GATEWAY_PORT}")


OVERRIDE = """\
services:
  app:
    environment:
      APP_CORS_ALLOWED_ORIGINS: %(origin)s
      APP_FEATURES_CACHE_MODE: ${SEC_CACHE_MODE:-off}
      APP_CACHE_REDIS_URL: redis://redis:6379
  gateway:
    ports: !override
      - "127.0.0.1:%(port)d:8080"
  redis:
    image: redis:7.4-alpine
    restart: unless-stopped
    command: ["redis-server", "--save", "", "--appendonly", "no"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 3s
      timeout: 3s
      retries: 10
"""


def sh(cmd, check_rc=True, timeout=900, mode="off"):
    env = _env()
    env["SEC_CACHE_MODE"] = mode
    r = sp.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    if check_rc and r.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))[:200]}\n{(r.stdout + r.stderr)[-1500:]}")
    return r.stdout.strip()


def compose(*args, mode="off", **kw):
    (WORK / "override.yml").write_text(OVERRIDE % {"origin": ORIGIN_OK, "port": GATEWAY_PORT})
    return sh(["docker", "compose", "-p", PROJECT, "--project-directory", str(ROOT), "-f", "docker-compose.yml",
               "-f", str(WORK / "override.yml"), *args], mode=mode, **kw)


def app_containers():
    return compose("ps", "-q", "app").split()


def container_state(cid):
    out = sh(["docker", "inspect", "-f", "{{.State.Health.Status}} {{.RestartCount}} {{.State.Running}}", cid])
    health, restarts, running = out.split()
    return health, int(restarts), running == "true"


def build():
    compose("build", "app", timeout=1800)


def _reach(u):
    try:
        return requests.get(u + "/health", timeout=3).status_code == 200
    except requests.RequestException:
        return False


def up(mode, replicas=None):
    """Dung stack voi cache `mode`, N replica app. Tao lai app + gateway de limiter va DNS sach."""
    global DIRECT
    replicas = replicas or REPLICAS
    if mode in ("redis", "tiered"):
        compose("up", "-d", "redis", mode=mode)
    else:
        compose("stop", "redis", mode=mode, check_rc=False)
    compose("up", "-d", "--force-recreate", "--scale", f"app={replicas}", "app", "gateway", mode=mode)
    deadline = time.time() + 300
    while time.time() < deadline:
        ids = app_containers()
        if len(ids) == replicas and all(container_state(i)[0] == "healthy" for i in ids) \
                and call("GET", "/health", ok5xx=(0, 502, 503)).status_code == 200:
            break
        time.sleep(2)
    else:
        raise RuntimeError("stack khong san sang:\n" + compose("logs", "--tail", "40", "app", "gateway", check_rc=False))
    time.sleep(8)       # gateway phan giai lai DNS moi 5 s: cho du replica vao upstream
    ips = []
    for cid in app_containers():
        ip = sh(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", cid]).split()[0]
        ips.append(f"http://{ip}:8080/api/v1")
    DIRECT = ips if all(_reach(u) for u in ips) else []
    BUDGET.reset()
    logs = compose("logs", "--no-color", "app", check_rc=False)
    seen = re.findall(r'cache\.mode"?\s*[:=]\s*"?(\w+)', logs)
    INFO.setdefault("boot", {})[mode] = {"replicas": replicas, "direct": len(DIRECT),
                                         "cache_log": seen[-1] if seen else "?"}
    print(f"[{mode}] {replicas} replica, direct={len(DIRECT)}, cache_log={INFO['boot'][mode]['cache_log']}", flush=True)


def down(volumes=False):
    compose("down", *(["-v"] if volumes else []), check_rc=False)


# ------------------------------------------------------------------ mo hinh bucket cua Nginx
class Budget:
    """Mo hinh limit_req 30r/m burst 20 nodelay tren /api/v1/auth/*: cho de KHONG bi 429 cua Nginx
    che mat ket qua cua test can nhieu request auth cung luc."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.tokens, self.t = CFG["nginx_burst"] + 1.0, time.monotonic()

    def take(self, n=1):
        rate = CFG["nginx_rate_per_min"] / 60.0
        cap = CFG["nginx_burst"] + 1.0
        while True:
            now = time.monotonic()
            self.tokens = min(cap, self.tokens + (now - self.t) * rate)
            self.t = now
            if self.tokens >= min(n + 1, cap):
                self.tokens -= n
                return
            time.sleep((min(n + 1, cap) - self.tokens) / rate + 0.2)


BUDGET = Budget()


# ------------------------------------------------------------------ du lieu
def login(email, pw=PASSWORD, base=None, budget=True, ok5xx=()):
    if budget and base is None:
        BUDGET.take(1)
    return call("POST", "/auth/login", base=base, ok5xx=ok5xx, json={"email": email, "password": pw})


def user(tag):
    """Dang nhap user `tag` (dang ky neu chua co; giu giua cac mode vi CSDL ben vung)."""
    f = WORK / "users.json"
    users = json.loads(f.read_text()) if f.exists() else {}
    email = users.setdefault(tag, f"{tag}_{uuid.uuid4().hex[:8]}@secmulti.local")
    f.write_text(json.dumps(users))
    r = login(email)
    if r.status_code == 401:
        BUDGET.take(1)
        must(call("POST", "/auth/register", json={"email": email, "username": email.split("@")[0][:40],
                                                  "password": PASSWORD}), "register", (200, 201))
        r = login(email)
    js = must(r, f"login {tag}", (200,))
    return {"email": email, "token": js["accessToken"], "refresh": js["refreshToken"]}


def data_of(n=5, secret=False):
    nodes = [{"id": f"n{i}", "type": "entity", "label": f"E{i}" + (MARKER if secret and i == 0 else ""),
              "x": i * 10, "y": i * 10} for i in range(n)]
    return {"nodes": nodes, "edges": [{"id": "e0", "from": "n0", "to": "n1"}]}


def put_body(title, data, version, public=False, kind="UML"):
    return {"title": title, "data": data, "version": version, "diagramType": kind, "isPublic": public}


def make_diagram(owner, title, public=False, secret=True):
    d = must(call("POST", "/diagrams", token=owner["token"], json={"title": title, "diagramType": "UML"}), "tao", (200, 201))
    j = must(call("PUT", f"/diagrams/{d['id']}", token=owner["token"],
                  json=put_body(title, data_of(secret=secret), d["version"], public)), "dat data", (200,))
    return {"id": d["id"], "version": j["version"], "title": title}


def make_share(owner, did, role="view", base=None):
    j = must(call("POST", f"/diagrams/{did}/shares", base=base, token=owner["token"], json={"role": role}), "share", (200, 201))
    return j["shareToken"], j["id"]


def pool(fn, items, workers=20):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(fn, items))


def spray(fn, n=12):
    """Chay fn() n lan tuan tu qua gateway de round-robin cham moi replica; tra ve cac Res."""
    return [fn() for _ in range(n)]


# ------------------------------------------------------------------ cac test
def setup(mode):
    CUR.update(mode=mode, test="setup")
    return {"mode": mode, "owner": user("owner"), "stranger": user("stranger"), "victim": user("victim")}


def authz_matrix(ctx, tag):
    """Test 5: sau khi lam nong cache, moi truy cap trai phep phai bi tu choi o moi replica (12 lan/ca)."""
    o, s = ctx["owner"], ctx["stranger"]
    A = make_diagram(o, "priv-A-" + tag)
    B = make_diagram(o, "priv-B-" + tag)
    view_a, _ = make_share(o, A["id"], "view")
    view_b, _ = make_share(o, B["id"], "view")
    did = A["id"]
    for _ in range(12):                                   # lam nong cache (chu so huu + token) tren moi replica
        call("GET", f"/diagrams/{did}", token=o["token"])
        call("GET", f"/shares/{view_a}")
        call("GET", f"/diagrams/{did}", share=view_a)
    pos = spray(lambda: call("GET", f"/diagrams/{did}", token=o["token"]))
    check(f"AZ0-{tag}", "owner doc duoc (doi chung duong)", all(r.status_code == 200 and MARKER in r.text for r in pos),
          [r.status_code for r in pos])
    pos = spray(lambda: call("GET", f"/diagrams/{B['id']}", share=view_b), 6)
    check(f"AZ1-{tag}", "VIEW token doc duoc so do cua no", all(r.status_code == 200 for r in pos), [r.status_code for r in pos])
    cases = [
        ("AZ2", "anonymous GET so do rieng tu", lambda: call("GET", f"/diagrams/{did}")),
        ("AZ3", "stranger GET so do rieng tu", lambda: call("GET", f"/diagrams/{did}", token=s["token"])),
        ("AZ4", "stranger PUT so do", lambda: call("PUT", f"/diagrams/{did}", token=s["token"],
                                                    json=put_body("hack", data_of(), A["version"]))),
        ("AZ5", "anonymous GET versions", lambda: call("GET", f"/diagrams/{did}/versions")),
        ("AZ6", "VIEW token PUT", lambda: call("PUT", f"/diagrams/{did}", share=view_a,
                                                json=put_body("hack", data_of(), A["version"]))),
        ("AZ7", "VIEW token tao version", lambda: call("POST", f"/diagrams/{did}/versions", share=view_a, json={"note": "x"})),
        ("AZ8", "token cua so do B doc so do A", lambda: call("GET", f"/diagrams/{did}", share=view_b)),
        ("AZ9", "token cua so do B PUT so do A", lambda: call("PUT", f"/diagrams/{did}", share=view_b,
                                                                json=put_body("hack", data_of(), A["version"]))),
        ("AZ10", "VIEW token tao share (chi owner)", lambda: call("POST", f"/diagrams/{did}/shares", share=view_a,
                                                                    json={"role": "edit"})),
    ]
    for cid, name, fn in cases:
        rs = spray(fn)
        check(f"{cid}-{tag}", name + " -> 401/403/404, khong ro ri",
              all(r.status_code in DENIED and not leaked(r) for r in rs), sorted({r.status_code for r in rs}))
    r = call("GET", f"/diagrams/{did}", token=o["token"]).json()
    check(f"AZ11-{tag}", "du lieu so do khong doi sau cac PUT trai phep", r["title"] == A["title"] and r["version"] == A["version"],
          (r["title"], r["version"]))
    pub = call("GET", "/diagrams/public?size=100").json()
    items = pub.get("content", []) if isinstance(pub, dict) else pub
    check(f"AZ12-{tag}", "so do rieng tu khong nam trong /diagrams/public", all(x.get("id") != did for x in items), "")
    # Go cong khai: cache da giu ban cong khai thi anonymous van doc duoc -> ro ri.
    P = make_diagram(o, "pub-" + tag, public=True)
    warm = spray(lambda: call("GET", f"/diagrams/{P['id']}"))
    check(f"AZ13-{tag}", "so do cong khai: anonymous doc duoc", all(r.status_code == 200 for r in warm), [r.status_code for r in warm])
    must(call("PUT", f"/diagrams/{P['id']}", token=o["token"],
              json=put_body(P["title"], data_of(secret=True), P["version"], public=False)), "go cong khai", (200,))
    rs = spray(lambda: call("GET", f"/diagrams/{P['id']}"), 18)
    check(f"AZ14-{tag}", "ngay sau khi go cong khai: anonymous khong con doc duoc o moi replica",
          all(r.status_code in DENIED and not leaked(r) for r in rs), sorted({r.status_code for r in rs}))


def t5_cache_authz(ctx):
    begin("T5 cache x authz")
    authz_matrix(ctx, "warm")
    if ctx["mode"] in ("redis", "tiered"):
        begin("T5b Redis ngung giua chung")
        compose("stop", "redis", mode=ctx["mode"])
        try:
            time.sleep(1)
            o = ctx["owner"]
            Z = make_diagram(o, "redis-down-" + uuid.uuid4().hex[:6])
            rs = spray(lambda: call("GET", f"/diagrams/{Z['id']}", token=o["token"], timeout=10), 9)
            check("RD1", "Redis chet: owner van doc duoc (fallback CSDL)", all(r.status_code == 200 for r in rs),
                  [r.status_code for r in rs])
            authz_matrix(ctx, "redisdown")
        finally:
            compose("up", "-d", "redis", mode=ctx["mode"])
            time.sleep(4)


def t6_body_cors(ctx):
    begin("T6 body 413 + CORS")
    o = ctx["owner"]
    big = b"{}" + b" " * (3 * 1024 * 1024 - 2)
    r = call("POST", "/diagrams?probe=1", data=big, headers={"Content-Type": "application/json"}, token=o["token"], timeout=30)
    try:
        js = r.json()
    except ValueError:
        js = {}
    check("BL1", "body 3 MiB qua gateway -> 413 JSON dung khung", r.status_code == 413 and js.get("status") == 413
          and js.get("path") == "/api/v1/diagrams", (r.status_code, r.text[:100]))
    A = make_diagram(o, "big-" + uuid.uuid4().hex[:6], secret=False)
    pad = {"nodes": [{"id": "n0", "type": "entity", "label": "x" * (2 * 1024 * 1024 + 4096), "x": 0, "y": 0}], "edges": []}
    r = call("PUT", f"/diagrams/{A['id']}", token=o["token"], json=put_body(A["title"], pad, A["version"]), timeout=30)
    check("BL2", "data > 2 MB (duoi gioi han Nginx) bi app tu choi, khong 5xx", r.status_code in (400, 413, 422), r.status_code)
    cur = call("GET", f"/diagrams/{A['id']}", token=o["token"]).json()
    check("BL3", "so do khong doi sau request qua lon", cur["version"] == A["version"], cur["version"])
    ok, bad = [], []
    for _ in range(9):
        ok.append(call("OPTIONS", "/diagrams", headers={"Origin": ORIGIN_OK, "Access-Control-Request-Method": "PUT",
                                                        "Access-Control-Request-Headers": "authorization,content-type"}))
        bad.append(call("OPTIONS", "/diagrams", headers={"Origin": ORIGIN_BAD, "Access-Control-Request-Method": "PUT"}))
    check("CR1", "preflight origin cho phep: ACAO = origin, moi replica",
          all(r.status_code == 200 and r.headers.get("Access-Control-Allow-Origin") == ORIGIN_OK for r in ok),
          sorted({(r.status_code, r.headers.get("Access-Control-Allow-Origin")) for r in ok}, key=str))
    check("CR2", "preflight origin la: khong co ACAO", all("Access-Control-Allow-Origin" not in r.headers for r in bad),
          sorted({(r.status_code, r.headers.get("Access-Control-Allow-Origin")) for r in bad}, key=str))
    g = call("GET", "/health", headers={"Origin": ORIGIN_BAD})
    check("CR3", "GET /health voi origin la: khong ACAO '*'", g.headers.get("Access-Control-Allow-Origin") not in ("*", ORIGIN_BAD),
          g.headers.get("Access-Control-Allow-Origin"))


def t4_share_revocation(ctx):
    begin("T4 thu hoi share qua replica")
    o = ctx["owner"]
    A = make_diagram(o, "rev-" + uuid.uuid4().hex[:6])
    rounds = 6 if QUICK else 25
    leaks, post_bad, reads, errors = [], 0, 0, []
    for i in range(rounds):
        role = "edit" if i % 2 else "view"
        tok, sid = make_share(o, A["id"], role)
        pre = [call("GET", f"/shares/{tok}"), call("GET", f"/diagrams/{A['id']}", share=tok)]
        if not all(r.status_code == 200 for r in pre):
            errors.append((i, [r.status_code for r in pre]))
        stop, log = threading.Event(), []

        def reader(k):
            while not stop.is_set():
                r = call("GET", f"/shares/{tok}") if k % 2 else call("GET", f"/diagrams/{A['id']}", share=tok)
                log.append((r.t0, r.status_code, MARKER in r.text))

        ths = [threading.Thread(target=reader, args=(k,)) for k in range(6)]
        [t.start() for t in ths]
        time.sleep(0.15)
        d = call("DELETE", f"/diagrams/{A['id']}/shares/{sid}", base=(DIRECT[0] if DIRECT else None), token=o["token"])
        t_del = time.perf_counter()
        if d.status_code != 204:
            errors.append((i, "delete", d.status_code))
        time.sleep(0.25)
        stop.set()
        [t.join() for t in ths]
        reads += len(log)
        leaks += [(i, s) for (t0, s, m) in log if t0 > t_del and (200 <= s < 300 or m)]
        after = spray(lambda: call("GET", f"/shares/{tok}"), 9) + spray(lambda: call("GET", f"/diagrams/{A['id']}", share=tok), 9)
        if role == "edit":
            after += spray(lambda: call("PUT", f"/diagrams/{A['id']}", share=tok,
                                        json=put_body(A["title"], data_of(), A["version"])), 6)
        bad = [r for r in after if r.status_code not in DENIED or leaked(r)]
        post_bad += len(bad)
        leaks += [(i, "after", r.status_code) for r in bad]
    INFO.setdefault("revocation", {})[ctx["mode"]] = {"rounds": rounds, "reads_during": reads, "leaks": len(leaks)}
    check("RV1", f"{rounds} vong tao -> doc -> DELETE(204) -> doc: 0 ro ri (reader song song, {reads} request)",
          not leaks and not errors, (leaks[:3], errors[:3]))
    check("RV2", "sau 204, moi request qua gateway deu 401/403/404", post_bad == 0, f"{post_bad} sai")


def t2_parallel_refresh(ctx):
    begin("T2 refresh song song")
    email = ctx["owner"]["email"]
    rs, sts = [], []
    for attempt in range(3):
        js = must(login(email), "login", (200,))
        r1 = js["refreshToken"]
        BUDGET.take(20)
        rs = pool(lambda _: call("POST", "/auth/refresh-token", json={"refreshToken": r1}), range(20), 20)
        sts = sorted(r.status_code for r in rs)
        if 429 in sts or 503 in sts:      # Nginx/limiter che mat ket qua: doi bucket day lai roi do lai
            print("   429/503 trong luc do, thu lai sau khi bucket day:", sts, flush=True)
            time.sleep(CFG["window_s"])
            BUDGET.reset()
            continue
        break
    wins = [r for r in rs if r.status_code == 200]
    check("RF1", "20 refresh song song cung 1 token: dung 1 thanh cong", len(wins) == 1, sts)
    check("RF2", "19 request con lai deu 401", all(r.status_code == 401 for r in rs if r.status_code != 200), sts)
    BUDGET.take(3)
    reuse = call("POST", "/auth/refresh-token", json={"refreshToken": r1})
    check("RF3", "dung lai token da xoay -> 401", reuse.status_code == 401, reuse.status_code)
    if wins:
        again = call("POST", "/auth/refresh-token", json={"refreshToken": wins[0].json()["refreshToken"]})
        # ADR-010 (Proposed): dung lai token cu phai thu hoi ca family -> token moi cung chet.
        check("RF4", "ADR-010: sau khi dung lai token cu, token moi cung family cung bi thu hoi (401)",
              again.status_code == 401, again.status_code)
    INFO.setdefault("refresh", {})[ctx["mode"]] = {str(s): sts.count(s) for s in set(sts)}


def t3_bulkhead_flood(ctx):
    begin("T3 bulkhead BCrypt flood")
    victim = ctx["victim"]
    before = {c: container_state(c)[1] for c in app_containers()}
    stop, health = threading.Event(), []

    def probe():
        while not stop.is_set():
            health.append(call("GET", "/health", timeout=5).status_code)
            time.sleep(0.1)

    def hit(i):
        base = DIRECT[i % len(DIRECT)] if DIRECT and i % 4 else None      # 3/4 truc tiep replica, 1/4 qua gateway
        if i % 5 == 0:
            return login(victim["email"], budget=False, base=base, ok5xx=(503,))      # mat khau dung
        return call("POST", "/auth/login", base=base, ok5xx=(503,),
                    json={"email": f"flood{uuid.uuid4().hex[:10]}@secmulti.local", "password": "wrong-" + uuid.uuid4().hex[:6]})

    pt = threading.Thread(target=probe)
    pt.start()
    rs, t0 = [], time.time()
    for _ in range(2 if QUICK else 4):
        rs += pool(hit, range(150), 60)
    stop.set()
    pt.join()
    cnt = {}
    for r in rs:
        cnt[r.status_code] = cnt.get(r.status_code, 0) + 1
    INFO.setdefault("flood", {})[ctx["mode"]] = {"requests": len(rs), "seconds": round(time.time() - t0, 1), "status": cnt,
                                                 "health_samples": len(health), "direct_replicas": len(DIRECT)}
    print("   flood:", cnt, "| health:", len(health), "mau", flush=True)
    odd = {s: c for s, c in cnt.items() if s not in (200, 401, 429, 503)}
    check("BH1", "flood chi cho ra 200/401/429/503 (khong 5xx khac, khong loi ket noi)", not odd, odd)
    s503 = [r for r in rs if r.status_code == 503]
    check("BH2", "moi 503 co Retry-After (ServiceBusyException)", all("Retry-After" in r.headers for r in s503), f"{len(s503)} x 503")
    check("BH3", "/health luon 200 trong luc flood", bool(health) and all(s == 200 for s in health),
          {s: health.count(s) for s in set(health)})
    after = {c: container_state(c) for c in app_containers()}
    check("BH4", "khong replica nao restart/unhealthy sau flood",
          all(h == "healthy" and rc == before.get(c, rc) and run for c, (h, rc, run) in after.items()), after)
    t_rec, ok, r = time.time(), False, None
    for _ in range(40):
        r = login(victim["email"], budget=False, ok5xx=(503,))
        if r.status_code == 200:
            ok = True
            break
        time.sleep(2 if r.status_code in (429, 503) else 3)
    check("BH5", "login hop le thanh cong sau khi flood ket thuc (<= 120 s)", ok,
          f"{time.time() - t_rec:.0f}s, last={r.status_code if r else None}")
    INFO["flood"][ctx["mode"]]["recovery_s"] = round(time.time() - t_rec, 1)
    BUDGET.reset()


def t1_rate_limit(ctx):
    """Test 1 (chay 1 lan, khong phu thuoc cache): gioi han hieu dung khi limiter la per-instance (ADR-024)."""
    begin("T1 rate limit nhieu replica")
    N, c = REPLICAS, CFG
    info = {"replicas": N, "cfg_ip": c["login_ip"], "cfg_principal": c["login_principal"]}
    T = 30 if QUICK else c["window_s"]

    def burst_one(base):
        """Tuan tu cung 1 email cho den 429 cua app (principal), roi nhieu email cho den 429 (IP)."""
        em, p = f"rl{uuid.uuid4().hex[:8]}@secmulti.local", 0
        while p < 200 and call("POST", "/auth/login", base=base, json={"email": em, "password": "wrong"}).status_code != 429:
            p += 1
        q = 0
        while q < 300 and call("POST", "/auth/login", base=base, json={
                "email": f"rl{uuid.uuid4().hex[:8]}@secmulti.local", "password": "wrong"}).status_code != 429:
            q += 1
        return p, p + q

    if DIRECT:
        per = [burst_one(b) for b in DIRECT]
        info["direct_per_replica"] = per
        info["direct_principal_total"], info["direct_ip_total"] = sum(p for p, _ in per), sum(i for _, i in per)
        check("RL1", f"moi replica tu gioi han: principal <= {c['login_principal']}+refill, IP <= {c['login_ip']}+refill",
              all(p <= c["login_principal"] + 3 and i <= c["login_ip"] + 4 for p, i in per), per)
        check("RL2", f"per-instance: tong IP qua {N} replica > 1 x limit (limiter KHONG dung chung)",
              info["direct_ip_total"] > c["login_ip"], info["direct_ip_total"])
        time.sleep(c["window_s"] + 2)      # de bucket cua app day lai truoc phan qua gateway
    else:
        info["direct"] = "bo qua: host khong toi duoc IP container (Docker Desktop?)"
    BUDGET.reset()

    def window(distinct):
        em = f"rg{uuid.uuid4().hex[:8]}@secmulti.local"
        passed = ng = ap = 0
        t0 = time.time()
        while time.time() - t0 < T:
            r = call("POST", "/auth/login", json={"email": f"rg{uuid.uuid4().hex[:8]}@secmulti.local" if distinct else em,
                                                   "password": "wrong"})
            if r.status_code == 429:
                ng, ap = ng + is_nginx_429(r), ap + (not is_nginx_429(r))
                time.sleep(0.5)
            else:
                passed += 1
        return {"passed": passed, "nginx_429": ng, "app_429": ap, "seconds": T}

    info["gateway_ip"] = window(True)
    time.sleep(c["window_s"] + 2)
    BUDGET.reset()
    info["gateway_principal"] = window(False)
    nginx_cap = c["nginx_burst"] + 1 + c["nginx_rate_per_min"] / 60.0 * T
    app_cap_ip = N * c["login_ip"] * (1 + T / c["window_s"])
    app_cap_pr = N * c["login_principal"] * (1 + T / c["window_s"])
    info["nginx_cap"], info["app_cap_ip"], info["app_cap_principal"] = round(nginx_cap), round(app_cap_ip), round(app_cap_pr)
    gi, gp = info["gateway_ip"], info["gateway_principal"]
    check("RL3", f"qua gateway, {T}s, 1 IP nhieu email: so lan qua <= Nginx cap (~{nginx_cap:.0f}) va <= N x limit app",
          gi["passed"] <= min(nginx_cap, app_cap_ip) + 3, gi)
    check("RL4", f"qua gateway, {T}s, 1 email: so lan qua <= N x principal-limit (x refill)", gp["passed"] <= app_cap_pr + 3, gp)
    check("RL5", "limiter van cho request hop le qua (khong khoa cung)", gi["passed"] > 0 and gp["passed"] > 0,
          (gi["passed"], gp["passed"]))
    INFO["rate"] = info
    print("   ", json.dumps(info), flush=True)


def run_mode(mode, first=False):
    CUR.update(mode=mode, test="up")
    up(mode)
    ctx = setup(mode)
    t5_cache_authz(ctx)
    t6_body_cors(ctx)
    t4_share_revocation(ctx)
    t2_parallel_refresh(ctx)
    if first:
        t1_rate_limit(ctx)
    t3_bulkhead_flood(ctx)
    save()


def save():
    out = WORK / "results"
    out.mkdir(exist_ok=True)
    (out / "secmulti.json").write_text(json.dumps({"results": RESULTS, "bad5xx": BAD5XX, "info": INFO}, indent=1, default=str))
