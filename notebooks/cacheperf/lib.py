"""Thu vien do + kiem thu cache so do (ADR-006) cho notebook diagramio-cache.ipynb.

Mot commit cua main, mot jar; 4 che do cache chon bang bien moi truong (ADR-016):
  APP_FEATURES_CACHE_MODE = off | caffeine | redis | tiered
Noi dung:
  1. Do hieu nang (ablation): mode x {1, 3 instance} x kich ban Z/U/W, tai dong (closed loop), 3 instance = client round-robin.
  2. Dung dung (correctness) khi cache dang nong, 2 instance: PUT / restore / delete / make-private.
  3. Bao mat khi cache dang nong: anonymous, nguoi la, token da thu hoi, token VIEW goi PUT, token cua P mo Q.
  4. Chiu loi (resilience): dung / treo Redis giua luc tai, chinh sach retry GET cua client.
Moi thu nam trong file nay de notebook ghi ra mot lan (%%writefile) va chay duoc tren Kaggle lan may local.
"""
import bisect
import http.client
import json
import os
import pathlib
import random
import re
import shutil
import signal
import statistics
import subprocess
import threading
import time
import urllib.parse
import multiprocessing as mp

import psutil
import requests

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/cacheperf"))
PASSWORD = "Bench#12345"
PG_CONTAINER = "diagramio_cacheperf_pg"
REDIS_CONTAINER = "diagramio_cacheperf_redis"
CFG = {}
SHAS = {}
MODES = ("off", "caffeine", "redis", "tiered")
ZERO = "00000000-0000-0000-0000-000000000000"


def load_cfg():
    global CFG
    CFG = json.loads((BASE / "config.json").read_text())
    return CFG


if (BASE / "config.json").exists():
    load_cfg()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def sh(cmd, check=True, timeout=None, quiet=False, tail=3000, cwd=None):
    r = subprocess.run(cmd, shell=True, text=True, capture_output=True, timeout=timeout,
                       executable="/bin/bash", cwd=cwd)
    out = (r.stdout + r.stderr).strip()
    if out and not quiet:
        print(out[-tail:])
    if check and r.returncode:
        raise RuntimeError(f"LOI ({r.returncode}): {cmd}\n{out[-2000:]}")
    return out


# ============================================================ git: chon commit tren main
def repo():
    return BASE / "work" / "_repo"


def git(*args, check=True):
    r = subprocess.run(["git", "-C", str(repo()), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def ensure_repo():
    url = CFG["repo_url"]
    if not (repo() / ".git").exists() and not (repo() / "HEAD").exists():
        repo().parent.mkdir(parents=True, exist_ok=True)
        sh(f"git clone -q {url} {repo()}", timeout=900)
    else:
        git("fetch", "-q", "--all", check=False)


def resolve_commit(label, ref):
    """Doi ref -> sha day du. Chi nhan commit la to tien cua origin/main (neu REQUIRE_MAIN)."""
    ensure_repo()
    ref = (ref or "").strip()
    if not ref:
        raise ValueError(f"{label}: chua nhap commit")
    try:
        sha = git("rev-parse", "--verify", f"{ref}^{{commit}}")
    except RuntimeError:
        raise ValueError(f"{label}: khong tim thay commit '{ref}' trong repo {CFG['repo_url']}")
    if CFG.get("require_main", True):
        r = subprocess.run(["git", "-C", str(repo()), "merge-base", "--is-ancestor", sha, "origin/main"])
        if r.returncode:
            raise ValueError(f"{label}: commit {sha[:7]} KHONG nam tren origin/main. "
                             "Merge vao main truoc (hoac dat REQUIRE_MAIN=False de thu).")
    SHAS[label] = sha
    info = git("log", "-1", "--format=%h%x1f%ad%x1f%an%x1f%s", "--date=short", sha).split("\x1f")
    return {"label": label, "sha": sha, "short": info[0], "date": info[1], "author": info[2], "subject": info[3]}


# ============================================================ build
def jar_path(label="main"):
    return BASE / "work" / "jars" / f"{label}.jar"


def build(label, sha, force=False):
    """Checkout commit vao worktree rieng, build jar (bo qua test), chep ra work/jars/<label>.jar."""
    key = BASE / "work" / "jars" / f"{label}.sha"
    if not force and jar_path(label).exists() and key.exists() and key.read_text() == sha:
        log(f"{label}: dung lai jar da build ({sha[:7]})")
        return
    wt = BASE / "work" / label
    if wt.exists():
        sh(f"git -C {repo()} worktree remove --force {wt}", check=False, quiet=True)
        shutil.rmtree(wt, ignore_errors=True)
    sh(f"git -C {repo()} worktree add -f --detach {wt} {sha}", quiet=True)
    sh(f"chmod +x {wt}/mvnw")
    t0 = time.time()
    sh(f"cd {wt} && ./mvnw -q -B clean package -DskipTests", timeout=2400, tail=2500)
    import glob
    jars = [j for j in glob.glob(str(wt / "target/*.jar")) if not j.endswith(("-plain.jar", ".original"))]
    assert jars, "Khong thay jar trong target/"
    jar_path(label).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(jars[0], jar_path(label))
    key.write_text(sha)
    log(f"{label}: build xong {time.time() - t0:.0f}s ({sha[:7]})")


# ============================================================ postgres (docker hoac local)
def psql(sql, db="postgres", check=True, stdin=None):
    p = CFG["pg"]
    if p["mode"] == "docker":
        cmd = ["docker", "exec", "-i", PG_CONTAINER, "psql", "-U", p["user"], "-d", db, "-v", "ON_ERROR_STOP=1", "-qAt"]
    else:
        cmd = ["psql", "-h", "localhost", "-p", str(p["port"]), "-U", p["user"], "-d", db, "-v", "ON_ERROR_STOP=1", "-qAt"]
    if stdin is None:
        cmd += ["-c", sql]
    r = subprocess.run(cmd, capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        raise RuntimeError(f"psql loi: {(sql or stdin)[:200]}\n{r.stderr}")
    return r.stdout.strip()


def start_pg():
    p = CFG["pg"]
    if p["mode"] == "docker":
        sh(f"docker rm -f {PG_CONTAINER}", check=False, quiet=True)
        args = " ".join(f"-c {k}={v}" for k, v in p["settings"].items())
        sh(f"docker run -d --name {PG_CONTAINER} -e POSTGRES_PASSWORD={p['password']} -e POSTGRES_USER={p['user']} "
           f"-p {p['port']}:5432 postgres:15-alpine {args}", quiet=True)
    for _ in range(60):
        try:
            if psql("select 1", check=False) == "1":
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Postgres khong len")
    log("Postgres san sang:", psql("select version()")[:60])


def stop_pg():
    if CFG["pg"]["mode"] == "docker":
        sh(f"docker rm -f {PG_CONTAINER}", check=False, quiet=True)


def reset_db(template=None):
    db = CFG["pg"]["db"]
    psql(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
    psql(f'CREATE DATABASE "{db}"' + (f' TEMPLATE "{template}"' if template else ""))


def _h(obj):
    import hashlib
    return hashlib.md5(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:6]


def _sha(label="main"):
    if label not in SHAS:
        raise RuntimeError(f"chua resolve_commit('{label}') — chay Buoc 4 truoc")
    return SHAS[label][:7]


def stamp():
    """Dau van tay: commit that + tham so anh huong ket qua. Doi commit/cau hinh => khong dung lai so cu."""
    return f"{_sha()}-{_h([CFG['seed'], CFG['load'], CFG['app'], CFG['cache'], CFG['pg']['settings']])}"


def template_name():
    return f"tpl_{_sha()}_{_h(CFG['seed'])}"


def template_exists(name):
    return psql(f"select 1 from pg_database where datname='{name}'") == "1"


# ============================================================ redis (docker hoac redis-server cuc bo)
class Redis:
    """Redis dung lam cache: khong luu dia, gioi han maxmemory, allkeys-lfu (ADR-006 muc 5).
    docker: redis:7.4-alpine. local: redis-server tren may (Kaggle: apt install redis-server)."""

    def __init__(self):
        self.mode = CFG["redis"]["mode"]
        self.port = CFG["redis"]["port"]
        self.proc = None
        self.paused = False

    @property
    def url(self):
        return f"redis://localhost:{self.port}"

    def _args(self):
        return ["redis-server", "--port", str(self.port) if self.mode == "local" else "6379", "--save", "",
                "--appendonly", "no", "--maxmemory", CFG["cache"]["redis_maxmemory"], "--maxmemory-policy", "allkeys-lfu"]

    def start(self):
        """Tao Redis MOI (rong)."""
        self.rm()
        if self.mode == "docker":
            cpus = f"--cpus {CFG['redis']['cpus']} " if CFG["redis"].get("cpus") else ""
            import shlex
            sh(f"docker run -d --name {REDIS_CONTAINER} {cpus}-p {self.port}:6379 redis:7.4-alpine "
               + " ".join(shlex.quote(a) for a in self._args()), quiet=True)
        else:
            self.proc = subprocess.Popen(self._args(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.paused = False
        self.wait()

    def wait(self, timeout=30):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                if self.cli("PING", check=False).strip() == "PONG":
                    return
            except Exception:
                pass
            time.sleep(0.3)
        raise RuntimeError("Redis khong len")

    def cli(self, *args, check=True):
        if self.mode == "docker":
            cmd = ["docker", "exec", REDIS_CONTAINER, "redis-cli", *args]
        else:
            cmd = ["redis-cli", "-p", str(self.port), *args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if check and r.returncode:
            raise RuntimeError(f"redis-cli {args}: {r.stderr}")
        return r.stdout

    def info(self):
        out = {}
        for line in self.cli("INFO", check=False).splitlines():
            if ":" in line and not line.startswith("#"):
                k, v = line.split(":", 1)
                out[k] = v.strip()
        return out

    def cpu_s(self):
        i = self.info()
        try:
            return float(i["used_cpu_sys"]) + float(i["used_cpu_user"])
        except (KeyError, ValueError):
            return float("nan")

    # --- loi gia lap
    def stop(self):
        """Dung han (mat ket noi, tu choi ket noi)."""
        if self.mode == "docker":
            sh(f"docker stop -t 0 {REDIS_CONTAINER}", quiet=True)
        elif self.proc:
            self.proc.kill()
            self.proc.wait()

    def restart(self):
        """Bat lai sau stop. Du lieu mat (khong luu dia) => cache rong."""
        if self.mode == "docker":
            sh(f"docker start {REDIS_CONTAINER}", quiet=True)
            self.wait()
        else:
            self.proc = subprocess.Popen(self._args(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.wait()

    def pause(self):
        """Treo (nhan ket noi nhung khong tra loi): gia lap Redis cham/ket."""
        if self.mode == "docker":
            sh(f"docker pause {REDIS_CONTAINER}", quiet=True)
        elif self.proc:
            self.proc.send_signal(signal.SIGSTOP)
        self.paused = True

    def unpause(self):
        if self.mode == "docker":
            sh(f"docker unpause {REDIS_CONTAINER}", check=False, quiet=True)
        elif self.proc:
            self.proc.send_signal(signal.SIGCONT)
        self.paused = False

    def rm(self):
        if self.mode == "docker":
            sh(f"docker rm -f {REDIS_CONTAINER}", check=False, quiet=True)
        elif self.proc:
            try:
                self.proc.send_signal(signal.SIGCONT)
            except Exception:
                pass
            self.proc.kill()
            self.proc.wait()
            self.proc = None


# ============================================================ app (N instance cung mot jar, khac cong)
def app_port(i):
    return CFG["app"]["base_port"] + i


def mgmt_port(i):
    return CFG["app"]["mgmt_base_port"] + i


def app_env(i, mode, redis_url=None, extra=None):
    p, c = CFG["pg"], CFG["cache"]
    env = dict(os.environ)
    env.update({
        "SPRING_DATASOURCE_URL": f"jdbc:postgresql://localhost:{p['port']}/{p['db']}",
        "SPRING_DATASOURCE_USERNAME": p["user"],
        "SPRING_DATASOURCE_PASSWORD": p["password"],
        "JWT_SECRET": "cacheperf-secret-" + "x" * 48,
        "SERVER_PORT": str(app_port(i)),
        "MANAGEMENT_SERVER_PORT": str(mgmt_port(i)),
        "APP_RATE_LIMIT_AUTH_ENABLED": "false",     # bo gioi han dang ky/dang nhap theo IP cua may do
        "APP_FEATURES_CACHE_MODE": mode,
        "APP_FEATURES_CACHE_MAXSIZE": c["caffeine_maxsize"],
        "APP_FEATURES_CACHE_TTL": c["ttl"],
        "APP_CACHE_REDIS_TIMEOUT": c["redis_timeout"],
    })
    if redis_url:
        env["APP_CACHE_REDIS_URL"] = redis_url
    env.update(extra or {})
    return env


def start_apps(mode, n, out, redis_url=None, extra=None):
    """Bat n instance song song. Tra ve list {proc, i, port, mport, api}."""
    out.mkdir(parents=True, exist_ok=True)
    import socket
    for i in range(n):          # cong dang co tien trinh khac nghe => health check se doc nham app cua nguoi khac
        for port in (app_port(i), mgmt_port(i)):
            with socket.socket() as sk:
                sk.settimeout(0.5)
                if sk.connect_ex(("127.0.0.1", port)) == 0:
                    raise RuntimeError(f"cong {port} da bi tien trinh khac dung; doi app.base_port/mgmt_base_port trong cau hinh")
    insts = []
    for i in range(n):
        logf = open(out / f"app{i}.log", "w")
        proc = subprocess.Popen(["java", *CFG["app"]["java_opts"], "-jar", str(jar_path())], env=app_env(i, mode, redis_url, extra),
                                stdout=logf, stderr=subprocess.STDOUT, cwd=str(BASE / "work"))
        insts.append({"proc": proc, "i": i, "port": app_port(i), "mport": mgmt_port(i),
                      "api": f"http://localhost:{app_port(i)}/api/v1", "log": out / f"app{i}.log"})
    t0 = time.time()
    pending = list(insts)
    while pending and time.time() - t0 < 240:
        for it in list(pending):
            if it["proc"].poll() is not None:
                raise RuntimeError(f"app{it['i']} thoat som (code {it['proc'].returncode}); xem {it['log']}")
            try:
                if requests.get(f"{it['api']}/health", timeout=2).status_code == 200:
                    pending.remove(it)
            except requests.RequestException:
                pass
        time.sleep(0.5)
    if pending:
        stop_apps(insts)
        raise TimeoutError("app khong len sau 240s")
    return insts


def stop_apps(insts):
    for it in insts or []:
        if it["proc"].poll() is None:
            it["proc"].terminate()
    for it in insts or []:
        try:
            it["proc"].wait(40)
        except subprocess.TimeoutExpired:
            it["proc"].kill()
            it["proc"].wait()


# ============================================================ seed
def user_email(i):
    return f"cache_user_{i}@bench.local"


def api0():
    return f"http://localhost:{app_port(0)}/api/v1"


SEED_SQL = r"""
-- Du lieu XAC DINH (md5 thay vi random()): giong het nhau moi phien. Ba cap kich thuoc nhu ADR-006:
-- 60% K1 KB, 30% K2 KB, 10% K3 KB. Noi dung la chuoi hex => nen it hon du lieu that, nen DB doc cham hon thuc te mot chut.
INSERT INTO diagrams (id,title,diagram_type,data,version,is_public,owner_id,created_at,updated_at)
SELECT md5('cd-'||g)::uuid, 'Diagram '||g, CASE WHEN g%2=0 THEN 'ERD' ELSE 'UML' END,
       (SELECT jsonb_build_object('nodes', jsonb_build_array(jsonb_build_object('id','n','label',
                 string_agg(md5('c'||g||'-'||k),'' ORDER BY k))),'edges','[]'::jsonb)
          FROM generate_series(1, s.kb*32) k),
       1, false, (SELECT id FROM users WHERE email='{OWNER}'), now() - interval '30 days', now() - interval '30 days'
FROM generate_series(1,{N}) g
CROSS JOIN LATERAL (SELECT CASE WHEN g%10=0 THEN {K3} WHEN g%10<=3 THEN {K2} ELSE {K1} END AS kb) s;
"""


def seed_template():
    """DB trong -> app chay Flyway -> dang ky user qua API -> seed SQL -> VACUUM ANALYZE -> chup template."""
    name = template_name()
    if template_exists(name):
        log(f"template {name} da co")
        return name
    s = CFG["seed"]
    reset_db(None)
    insts = start_apps("off", 1, BASE / "results" / "seed")
    try:
        for i in range(1, s["users"] + 1):
            r = requests.post(api0() + "/auth/register", json={"username": f"cache_user_{i}", "email": user_email(i),
                                                                "password": PASSWORD}, timeout=30)
            if r.status_code not in (200, 201):
                raise RuntimeError(f"register {i}: {r.status_code} {r.text[:200]}")
    finally:
        stop_apps(insts)
    t0 = time.time()
    k1, k2, k3 = s["kb"]
    psql(None, db=CFG["pg"]["db"], stdin=SEED_SQL.format(OWNER=user_email(1), N=s["diagrams"], K1=k1, K2=k2, K3=k3))
    psql("VACUUM (ANALYZE)", db=CFG["pg"]["db"])
    sz = psql("select pg_size_pretty(pg_total_relation_size('diagrams'))", db=CFG["pg"]["db"])
    mb = psql("select round(sum(octet_length(data::text))/1048576.0) from diagrams", db=CFG["pg"]["db"])
    psql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    psql(f'CREATE DATABASE "{name}" TEMPLATE "{CFG["pg"]["db"]}"')
    log(f"seed {name}: {s['diagrams']} so do, ~{mb} MB JSON, bang diagrams {sz}, {time.time() - t0:.0f}s")
    return name


def seed_ids():
    """Id theo thu tu hang Zipf (xao tron xac dinh, de so do hot khong chi la so do nho)."""
    ids = [r for r in psql("select id from diagrams where title like 'Diagram %' order by md5(id::text)",
                           db=CFG["pg"]["db"]).split("\n") if r]
    return ids


def zipf_cum(n, s=1.0):
    cum, t = [], 0.0
    for r in range(1, n + 1):
        t += 1.0 / (r ** s)
        cum.append(t)
    return cum


# ============================================================ client + tai
def login(i, base=None):
    r = requests.post((base or api0()) + "/auth/login", json={"email": user_email(i), "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    return r.json()["accessToken"]


def _hdr(tok):
    return {"Authorization": "Bearer " + tok} if tok else {}


class Client:
    """Client HTTP toi gian (http.client, keep-alive, 1 ket noi cho moi instance) — nhe hon `requests`."""

    def __init__(self):
        self.conns = {}

    def request(self, method, url, headers=None, json_body=None, timeout=60, raw=None):
        u = urllib.parse.urlsplit(url)
        c = self.conns.get(u.netloc)
        if c is None:
            c = self.conns[u.netloc] = http.client.HTTPConnection(u.netloc, timeout=timeout)
        h, body = dict(headers or {}), raw
        if json_body is not None:
            body = json.dumps(json_body)
            h["Content-Type"] = "application/json"
        try:
            c.request(method, u.path + ("?" + u.query if u.query else ""), body, h)
            r = c.getresponse()
            return r.status, r.read()
        except (http.client.HTTPException, OSError):
            c.close()
            self.conns.pop(u.netloc, None)
            raise


class _Resp:
    def __init__(self, status, data):
        self.status_code, self.data = status, data

    def json(self):
        return json.loads(self.data)


def _call(cl, method, url, label, headers=None, json=None, timeout=60):
    t0 = time.perf_counter()
    try:
        status, data = cl.request(method, url, headers, json, timeout=timeout)
        return _Resp(status, data), (label, status, (time.perf_counter() - t0) * 1000, len(data))
    except (http.client.HTTPException, OSError):
        return None, (label, 0, (time.perf_counter() - t0) * 1000, 0)


def _pick(ctx, rng):
    ids = ctx["ids"]
    if ctx["kind"] == "U":
        return ids[rng.randrange(len(ids))]
    cum = ctx["cum"]
    return ids[min(bisect.bisect_left(cum, rng.random() * cum[-1]), len(ids) - 1)]


def _iteration(ctx, sess, rng, st):
    """Z/U: 1 GET. W: GET, va 10% luot do them 1 PUT (version lay tu chinh GET do) len cung so do."""
    apis = ctx["apis"]
    base = apis[st["rr"] % len(apis)]       # round-robin client-side giua cac instance
    st["rr"] += 1
    did = _pick(ctx, rng)
    h = _hdr(ctx["token"])
    r, rec = _call(sess, "GET", f"{base}/diagrams/{did}", "get", headers=h)
    recs = [rec]
    if ctx["kind"] == "W" and r is not None and r.status_code == 200 and rng.random() < ctx.get("put_ratio", 0.1):
        d = r.json()
        body = {"title": d["title"], "diagramType": d["diagramType"], "version": d["version"], "data": d["data"]}
        _, rec2 = _call(sess, "PUT", f"{apis[rng.randrange(len(apis))]}/diagrams/{did}", "put", headers=h, json=body)
        recs.append(rec2)
    return recs


def _worker(args):
    ctx, wid, threads, warm_s, dur_s = args
    out, lock = [], threading.Lock()
    t_start = time.time()
    t_meas, t_end = t_start + warm_s, t_start + warm_s + dur_s
    cpu0 = time.process_time()

    def run(k):
        rng = random.Random(1000 * wid + k)
        sess = Client()
        st = {"rr": wid * 131 + k}
        local = []
        while time.time() < t_end:
            recs = _iteration(ctx, sess, rng, st)
            if time.time() >= t_meas:
                local.extend(recs)
        with lock:
            out.extend(local)

    ths = [threading.Thread(target=run, args=(k,)) for k in range(threads)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    return {"recs": out, "cpu_frac": (time.process_time() - cpu0) / max(time.time() - t_start, 1e-6)}


def pct(sorted_vals, q):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * q
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def cpu_s(proc):
    try:
        t = psutil.Process(proc.pid).cpu_times()
        return t.user + t.system
    except psutil.Error:
        return float("nan")


def rss_mb(proc):
    try:
        return psutil.Process(proc.pid).memory_info().rss / 1e6
    except psutil.Error:
        return float("nan")


DB_Q = """select coalesce(sum(calls),0), coalesce(sum(total_exec_time),0), coalesce(sum(shared_blks_hit),0),
 coalesce(sum(shared_blks_read),0) from pg_stat_statements
 where dbid=(select oid from pg_database where datname=current_database()) and query not ilike '%pg_stat_statements%'"""


def db_stats():
    r = psql(DB_Q, db=CFG["pg"]["db"], check=False)
    try:
        calls, ms, hit, read = [float(x) for x in r.split("|")]
    except ValueError:
        return None
    return {"calls": calls, "ms": ms, "blks": hit + read}


_METRIC = re.compile(r'^(cache_gets_total|diagramio_cache_failures_total|cache_evictions_total)\{([^}]*)\}\s+([0-9.eE+-]+)\s*$')


def cache_counters(insts):
    """Cong cac counter cache cua moi instance (management port, /actuator/prometheus)."""
    tot = {}
    for it in insts:
        try:
            text = requests.get(f"http://localhost:{it['mport']}/actuator/prometheus", timeout=5).text
        except requests.RequestException:
            continue
        for line in text.splitlines():
            m = _METRIC.match(line)
            if not m:
                continue
            lab = dict(re.findall(r'(\w+)="([^"]*)"', m.group(2)))
            if lab.get("cache") != "diagram":
                continue
            key = (m.group(1), lab.get("layer", ""), lab.get("result") or lab.get("kind", ""))
            tot[key] = tot.get(key, 0.0) + float(m.group(3))
    return tot


def hit_stats(mode, d):
    """Tu hieu counter -> (so luot hoi cache, so luot trung, ti le trung, loi redis, bo qua redis). Dinh nghia nhu ADR-006 muc 10."""
    g = lambda layer, res: d.get(("cache_gets_total", layer, res), 0.0)
    if mode == "caffeine":
        asks, hits = g("local", "hit") + g("local", "miss"), g("local", "hit")
    elif mode == "redis":
        asks, hits = g("redis", "hit") + g("redis", "miss"), g("redis", "hit")
    elif mode == "tiered":
        asks, hits = g("local", "hit") + g("local", "miss"), g("local", "hit") + g("redis", "hit")
    else:
        asks = hits = 0.0
    return {"asks": asks, "hits": hits, "hit_ratio": (hits / asks) if asks else None,
            "local_hits": g("local", "hit"), "redis_hits": g("redis", "hit"),
            "redis_errors": d.get(("diagramio_cache_failures_total", "redis", "error"), 0.0),
            "redis_bypass": d.get(("diagramio_cache_failures_total", "redis", "bypass"), 0.0)}


def _delta(a, b):
    return {k: b.get(k, 0.0) - a.get(k, 0.0) for k in set(a) | set(b)}


def measure(kind, ctx, conc, insts, redis, warm_s, dur_s, mode):
    """Mot phep do tai dong. Snapshot CPU/SQL/counter ngay SAU warm-up de khong tinh pha lam nong."""
    per_proc = CFG["load"]["threads_per_proc"]
    nproc = max(1, -(-conc // per_proc))
    base_t, extra = divmod(conc, nproc)
    tpp = [base_t + (1 if i < extra else 0) for i in range(nproc)]
    ctx = {**ctx, "kind": kind}
    psql("select pg_stat_statements_reset()", db=CFG["pg"]["db"], check=False)
    pool = mp.get_context("fork").Pool(nproc)
    try:
        t0 = time.time()
        fut = pool.map_async(_worker, [(ctx, w, tpp[w], warm_s, dur_s) for w in range(nproc)])
        time.sleep(max(warm_s - (time.time() - t0), 0))
        psql("select pg_stat_statements_reset()", db=CFG["pg"]["db"], check=False)
        cpu0 = sum(cpu_s(i["proc"]) for i in insts)
        rcpu0 = redis.cpu_s() if redis else 0.0
        c0 = cache_counters(insts)
        res = fut.get()
        cpu1 = sum(cpu_s(i["proc"]) for i in insts)
        rcpu1 = redis.cpu_s() if redis else 0.0
        c1 = cache_counters(insts)
        db1 = db_stats()
        rinfo = redis.info() if redis else {}
    finally:
        pool.close()
        pool.join()
    recs = [r for x in res for r in x["recs"]]
    n_all = len(recs)
    client_cpu = max(x["cpu_frac"] for x in res)
    out = {"scenario": kind, "conc": conc, "n": n_all, "client_cpu": round(client_cpu, 2), "client_bound": client_cpu > 0.85,
           "rss_mb": round(sum(rss_mb(i["proc"]) for i in insts) / len(insts), 0), "labels": {}}
    for lab in sorted({r[0] for r in recs}):
        rr = [r for r in recs if r[0] == lab]
        ok = [r for r in rr if r[1] == 200 or (lab == "put" and r[1] == 409)]
        lat = sorted(r[2] for r in rr if r[1] == 200)
        out["labels"][lab] = {
            "n": len(rr), "ok": len(ok), "errors": len(rr) - len(ok),
            "s5xx": sum(1 for r in rr if r[1] == 0 or r[1] >= 500), "conflicts": sum(1 for r in rr if r[1] == 409),
            "p50": pct(lat, .5), "p95": pct(lat, .95), "p99": pct(lat, .99),
            "mean": statistics.fmean(lat) if lat else None,
            "bytes": statistics.fmean([r[3] for r in rr if r[1] == 200]) if lat else None}
    out["rps"] = sum(v["ok"] for v in out["labels"].values()) / dur_s
    if n_all:
        out["cpu_ms_per_req"] = (cpu1 - cpu0) * 1000.0 / n_all
        out["redis_cpu_ms_per_req"] = (rcpu1 - rcpu0) * 1000.0 / n_all if redis else 0.0
        if db1:
            out["db_ms_per_req"] = db1["ms"] / n_all
            out["db_calls_per_req"] = db1["calls"] / n_all
    out.update(hit_stats(mode, _delta(c0, c1)))
    if rinfo:
        out["redis_used_mb"] = float(rinfo.get("used_memory", 0)) / 1048576
        out["redis_evicted_keys"] = float(rinfo.get("evicted_keys", 0))
    return out


# ============================================================ phien do hieu nang
def result_file():
    return BASE / "results" / "cache" / "measures.jsonl"


def done_keys():
    f = result_file()
    return {json.loads(l)["key"] for l in f.read_text().splitlines() if l.strip()} if f.exists() else set()


def meas_key(rep, mode, ninst, kind):
    return f"{stamp()}|r{rep}|{mode}|n{ninst}|{kind}"


def make_ctx(insts, token, ids):
    return {"apis": [i["api"] for i in insts], "token": token, "ids": ids, "cum": zipf_cum(len(ids), CFG["load"]["zipf_s"]),
            "put_ratio": CFG["load"]["put_ratio"]}


def run_session(rep, mode, ninst, kind):
    key = meas_key(rep, mode, ninst, kind)
    if key in done_keys():
        log(f"{key}: da co")
        return
    reset_db(seed_template())
    redis = None
    insts = []
    try:
        if mode in ("redis", "tiered"):
            redis = Redis()
            redis.start()
        insts = start_apps(mode, ninst, BASE / "results" / "cache" / f"r{rep}_{mode}_n{ninst}_{kind}",
                           redis.url if redis else None)
        psql("CREATE EXTENSION IF NOT EXISTS pg_stat_statements", db=CFG["pg"]["db"], check=False)
        ids = seed_ids()
        ctx = make_ctx(insts, login(1), ids)
        L = CFG["load"]
        # lam nong JVM/pool bang tai doc nhe (khong lam day cache: dung id ngau nhien it) roi do that, co warm-up cua chinh kich ban
        measure("U", {**ctx, "ids": ids[:50], "cum": zipf_cum(50)}, 4, insts, redis, 0, 2, mode)
        ctx["token"] = login(1)
        m = measure(kind, ctx, L["conc"], insts, redis, L["warmup_s"], L["duration_s"], mode)
        m.update({"rep": rep, "mode": mode, "ninst": ninst, "kind": kind, "stamp": stamp(), "key": key})
        result_file().parent.mkdir(parents=True, exist_ok=True)
        with open(result_file(), "a") as f:
            f.write(json.dumps(m) + "\n")
        g = m["labels"]["get"]
        log(f"r{rep} {mode:8s} n={ninst} {kind}: {m['rps']:.0f} rps | GET p50={g['p50'] and round(g['p50'], 1)} "
            f"p95={g['p95'] and round(g['p95'], 1)} ms | hit={m['hit_ratio'] and round(m['hit_ratio'], 2)} | "
            f"5xx={sum(v['s5xx'] for v in m['labels'].values())}{' CLIENT-BOUND' if m['client_bound'] else ''}")
    finally:
        stop_apps(insts)
        if redis:
            redis.rm()


def run_all(modes, ninsts, kinds, reps):
    """ABBA: lan 1 di thuan thu tu mode, lan 2 di nguoc => thu tu/nhiet may khong thien vi mot mode."""
    for rep in range(1, reps + 1):
        order = list(modes) if rep % 2 else list(modes)[::-1]
        for ninst in ninsts:
            for kind in kinds:
                for mode in order:
                    run_session(rep, mode, ninst, kind)


# ============================================================ k6 (tai mo) cho cac kich ban cache
K6_SCRIPT = pathlib.Path(__file__).with_name("k6") / "cache_read.js"


def k6_cmd():
    """Tra ve (lenh, cach map duong dan). Uu tien k6 cai san; khong co thi dung docker grafana/k6 (network host)."""
    b = os.environ.get("K6_BIN") or shutil.which("k6")
    if b:
        return [b], lambda p: str(p)
    if shutil.which("docker") and sh("docker image ls -q grafana/k6", check=False, quiet=True):
        work = str(BASE / "work")
        return ["docker", "run", "--rm", "--network", "host", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{work}:{work}", "-v", f"{K6_SCRIPT.parent}:{K6_SCRIPT.parent}",
                "grafana/k6"], lambda p: str(p)
    return None, None


def measure_k6(kind, ctx, rate, insts, warm_s, dur_s, max_vus=400):
    """Tai MO (constant-arrival-rate): `rate` luot/giay bat ke server cham => khong bi coordinated omission."""
    base_cmd, _ = k6_cmd()
    if not base_cmd:
        raise RuntimeError("Khong co k6 (dat K6_BIN, hoac pull grafana/k6)")
    work = BASE / "work" / "k6"
    work.mkdir(parents=True, exist_ok=True)
    ctx_f, out_f = work / "ctx.json", work / f"summary_{kind}.json"
    ctx_f.write_text(json.dumps({k: ctx[k] for k in ("apis", "token", "ids", "cum")}))
    out_f.unlink(missing_ok=True)
    cmd = [*base_cmd, "run", "--quiet", "--no-usage-report", "--summary-export", str(out_f), "--summary-trend-stats",
           "avg,p(50),p(95),p(99)", "-e", f"CTX={ctx_f}", "-e", f"KIND={kind}", "-e", f"RATE={rate}", "-e", f"WARM={warm_s}",
           "-e", f"DUR={dur_s}", "-e", f"MAX_VUS={max_vus}", "-e", f"PUT_RATIO={ctx.get('put_ratio', 0.1)}", str(K6_SCRIPT)]
    r = subprocess.run(cmd, text=True, capture_output=True)
    if not out_f.exists():
        raise RuntimeError(f"k6 loi ({r.returncode}): {(r.stdout + r.stderr)[-1500:]}")
    s = json.loads(out_f.read_text())
    mv = lambda n: s.get("metrics", {}).get(n, {}).get("values", s.get("metrics", {}).get(n, {}))
    lat, ok, err = mv("req_ms"), mv("req_ok"), mv("req_errors")
    dropped = int(mv("dropped_iterations{scenario:measure}").get("count", 0))
    return {"p50": lat.get("p(50)"), "p95": lat.get("p(95)"), "p99": lat.get("p(99)"), "rps": int(ok.get("count", 0)) / dur_s,
            "errors": int(err.get("count", 0)), "dropped": dropped, "rate": rate}


def run_k6_session(mode, ninst, kind="Z", factors=(0.5, 1.0, 1.5)):
    """Doi chieu tai dong (Python) voi tai mo (k6) tren cung mot cau hinh. Ghi results/cache/k6.jsonl."""
    reset_db(seed_template())
    redis, insts = None, []
    try:
        if mode in ("redis", "tiered"):
            redis = Redis()
            redis.start()
        insts = start_apps(mode, ninst, BASE / "results" / "cache" / f"k6_{mode}_n{ninst}", redis.url if redis else None)
        psql("CREATE EXTENSION IF NOT EXISTS pg_stat_statements", db=CFG["pg"]["db"], check=False)
        ctx = make_ctx(insts, login(1), seed_ids())
        L = CFG["load"]
        closed = measure(kind, ctx, L["conc"], insts, redis, L["warmup_s"], L["duration_s"], mode)
        g = closed["labels"]["get"]
        rows = [{"mode": mode, "ninst": ninst, "engine": "python (dong)", "rate": None, "rps": closed["rps"], "p50": g["p50"],
                 "p95": g["p95"], "p99": g["p99"], "dropped": 0, "errors": g["errors"]}]
        ctx["token"] = login(1)
        for f in factors:
            m = measure_k6(kind, ctx, max(1, round(closed["rps"] * f)), insts, L["warmup_s"], L["duration_s"])
            rows.append({"mode": mode, "ninst": ninst, "engine": f"k6 (mo) {f}x", **m})
        return rows
    finally:
        stop_apps(insts)
        if redis:
            redis.rm()


# ============================================================ 2+3. dung dung va bao mat khi cache nong
class Api:
    """Goi API bang requests (cho test; khong do thoi gian). Moi lenh nhan base (instance) va token / share-token."""

    def __init__(self):
        self.s = requests.Session()

    def call(self, method, base, path, tok=None, share=None, json_body=None):
        h = {}
        if tok:
            h["Authorization"] = "Bearer " + tok
        if share:
            h["X-Share-Token"] = share
        r = self.s.request(method, base + path, headers=h, json=json_body, timeout=30)
        try:
            body = r.json() if r.content else None
        except ValueError:
            body = None
        return r.status_code, body, r.text


def register_login(api, base, name):
    em = f"{name}_{int(time.time() * 1000) % 10**9}@bench.local"
    r = api.s.post(base + "/auth/register", json={"username": name[:40], "email": em, "password": PASSWORD}, timeout=30)
    assert r.status_code in (200, 201), f"register {name}: {r.status_code} {r.text[:200]}"
    r = api.s.post(base + "/auth/login", json={"email": em, "password": PASSWORD}, timeout=30)
    assert r.status_code == 200, f"login {name}: {r.status_code} {r.text[:200]}"
    return r.json()["accessToken"]


def _marker(tag):
    return {"nodes": [{"id": "n1", "label": f"MARK-{tag}"}], "edges": []}


def _put(api, base, did, tok, version, tag, public=None, share=None, title="T"):
    body = {"title": title, "diagramType": "UML", "version": version, "data": _marker(tag)}
    if public is not None:
        body["isPublic"] = public
    return api.call("PUT", base, f"/diagrams/{did}", tok=tok, share=share, json_body=body)


def _new_diagram(api, base, tok, tag, public=False):
    st, b, _ = api.call("POST", base, "/diagrams", tok=tok, json_body={"title": f"cache-test-{tag}", "diagramType": "UML"})
    assert st == 201, f"tao so do: {st} {b}"
    did = b["id"]
    st, b, _ = _put(api, base, did, tok, b["version"], tag + "-v1", public=public)
    assert st == 200, f"PUT dau: {st} {b}"
    return did, b["version"]


def _warm(api, bases, did, tok=None, share=None, n=4):
    for _ in range(n):
        for b in bases:
            api.call("GET", b, f"/diagrams/{did}", tok=tok, share=share)


def _check(rows, mode, name, expect, got, detail="", leak=False):
    ok = (got in expect) if isinstance(expect, (set, tuple, list)) else (got == expect)
    rows.append({"mode": mode, "case": name, "expect": "/".join(map(str, sorted(expect))) if isinstance(expect, (set, tuple, list)) else str(expect),
                 "got": got, "leak": leak, "pass": bool(ok) and not leak, "detail": detail})
    return ok


def run_correctness(mode, bases, tok):
    """Cache nong: moi thay doi o instance A phai hien ngay o instance B (va nguoc lai) o lan doc ke tiep."""
    api, A, B = Api(), bases[0], bases[1]
    rows = []
    other = register_login(api, A, "stranger_c")
    tag = f"{mode}{int(time.time()) % 100000}"
    seen = lambda body, t: isinstance(body, dict) and f"MARK-{t}" in json.dumps(body.get("data"))

    # --- 1. PUT o A, doc o B
    did, v = _new_diagram(api, A, tok, tag)
    _warm(api, bases, did, tok)
    st, b, _ = api.call("GET", B, f"/diagrams/{did}", tok=tok)
    _check(rows, mode, "doc nong truoc khi sua: B thay v1", True, st == 200 and seen(b, tag + "-v1"))
    st, b, _ = _put(api, A, did, tok, v, tag + "-v2")
    _check(rows, mode, "PUT o A -> 200", 200, st)
    v2 = b["version"] if isinstance(b, dict) else None
    st, b, _ = api.call("GET", B, f"/diagrams/{did}", tok=tok)
    _check(rows, mode, "PUT o A -> GET o B thay du lieu moi ngay", True, st == 200 and seen(b, tag + "-v2") and b["version"] == v2,
           f"version={b.get('version') if isinstance(b, dict) else None}, ky vong {v2}")
    st, b, _ = api.call("GET", A, f"/diagrams/{did}", tok=tok)
    _check(rows, mode, "PUT o A -> GET o A thay du lieu moi", True, st == 200 and seen(b, tag + "-v2"))
    st, _, _ = _put(api, B, did, tok, v, tag + "-stale")          # version cu
    _check(rows, mode, "PUT version cu o B -> 409", 409, st)
    st, b, _ = api.call("GET", A, f"/diagrams/{did}", tok=tok)
    _check(rows, mode, "sau 409: du lieu luu khong doi", True, st == 200 and seen(b, tag + "-v2") and not seen(b, tag + "-stale"))

    # --- 2. restore o B, doc o A
    st, vb, _ = api.call("POST", A, f"/diagrams/{did}/versions", tok=tok, json_body={"note": "snap-v2", "version": v2})
    _check(rows, mode, "tao snapshot -> 201", 201, st)
    snap = vb["id"] if isinstance(vb, dict) else None
    st, b, _ = api.call("GET", B, f"/diagrams/{did}", tok=tok)
    cur = b["version"] if isinstance(b, dict) else v2
    st, b, _ = _put(api, A, did, tok, cur, tag + "-v3")
    v3 = b["version"] if isinstance(b, dict) else None
    _warm(api, bases, did, tok)
    st, _, _ = api.call("POST", B, f"/diagrams/{did}/versions/{snap}/restore", tok=tok)
    _check(rows, mode, "restore o B -> 200", 200, st)
    st, b, _ = api.call("GET", A, f"/diagrams/{did}", tok=tok)
    _check(rows, mode, "restore o B -> GET o A thay du lieu snapshot ngay", True, st == 200 and seen(b, tag + "-v2") and not seen(b, tag + "-v3"),
           f"version={b.get('version') if isinstance(b, dict) else None}")
    st, b, _ = api.call("GET", B, f"/diagrams/{did}", tok=tok)
    _check(rows, mode, "restore o B -> GET o B thay du lieu snapshot", True, st == 200 and seen(b, tag + "-v2"))

    # --- 3. make-private: cong khai (nong) -> rieng tu o A -> B tu choi dung ma
    pdid, pv = _new_diagram(api, A, tok, tag + "-pub", public=True)
    _warm(api, bases, pdid, None)       # anonymous doc duoc vi cong khai, nong ca hai instance
    _warm(api, bases, pdid, other)
    st, b, _ = api.call("GET", B, f"/diagrams/{pdid}")
    _check(rows, mode, "so do cong khai: anonymous o B -> 200", 200, st)
    st, b, _ = _put(api, A, pdid, tok, pv, tag + "-pub", public=False)
    _check(rows, mode, "make-private o A -> 200", 200, st)
    for who, t, want in (("anonymous", None, 401), ("nguoi la", other, 403)):
        st, b, txt = api.call("GET", B, f"/diagrams/{pdid}", tok=t)
        _check(rows, mode, f"sau make-private: {who} o B -> {want}", want, st, leak=f"MARK-{tag}-pub" in txt)
    st, b, txt = api.call("GET", B, f"/diagrams/{pdid}", tok=tok)
    _check(rows, mode, "sau make-private: chu so huu o B -> 200", 200, st)

    # --- 4. delete o A -> B 404 (kem token chia se cua so do do)
    st, sh_, _ = api.call("POST", A, f"/diagrams/{did}/shares", tok=tok, json_body={"role": "view"})
    stoken = sh_["shareToken"] if isinstance(sh_, dict) else None
    _warm(api, bases, did, tok)
    _warm(api, bases, did, share=stoken)
    st, _, _ = api.call("DELETE", A, f"/diagrams/{did}", tok=tok)
    _check(rows, mode, "DELETE o A -> 204", 204, st)
    for who, kw, want in (("chu so huu", {"tok": tok}, 404), ("anonymous", {}, 404), ("nguoi la", {"tok": other}, 404),
                          ("token chia se cu", {"share": stoken}, 404)):
        st, b, txt = api.call("GET", B, f"/diagrams/{did}", **kw)
        _check(rows, mode, f"sau DELETE: {who} o B -> {want}", want, st, leak=f"MARK-{tag}" in txt)
    st, _, _ = api.call("GET", B, f"/shares/{stoken}")
    _check(rows, mode, "sau DELETE: /shares/{token} o B -> 404", 404, st)
    return rows


def run_security(mode, bases, tok):
    """Cache nong roi moi tan cong. Mong doi: 401/403/404 va than phan hoi KHONG chua du lieu so do."""
    api, A, B = Api(), bases[0], bases[1]
    rows = []
    stranger = register_login(api, A, "stranger_s")
    tag = f"S{mode}{int(time.time()) % 100000}"
    P, pv = _new_diagram(api, A, tok, tag + "P")
    Q, qv = _new_diagram(api, A, tok, tag + "Q")
    secP, secQ = f"MARK-{tag}P", f"MARK-{tag}Q"
    leaks = lambda txt, *s: any(x in txt for x in s)

    def mk(role, did=P):
        st, b, _ = api.call("POST", A, f"/diagrams/{did}/shares", tok=tok, json_body={"role": role})
        assert st in (200, 201), f"tao share {role}: {st} {b}"
        return b["shareToken"], b["id"]

    tv, tv_id = mk("view")
    tr, tr_id = mk("view")
    # nong cache bang moi duong hop le
    _warm(api, bases, P, tok)
    _warm(api, bases, Q, tok)
    _warm(api, bases, P, share=tv)
    _warm(api, bases, P, share=tr)
    st, b, _ = api.call("GET", B, f"/diagrams/{P}", share=tr)
    _check(rows, mode, "doi chung: token view hop le doc P -> 200", 200, st)
    st, _, _ = api.call("DELETE", A, f"/diagrams/{P}/shares/{tr_id}", tok=tok)
    _check(rows, mode, "thu hoi token (DELETE share) -> 204", 204, st)

    def deny(name, method, base, path, want, **kw):
        st, b, txt = api.call(method, base, path, **kw)
        _check(rows, mode, name, want, st, leak=leaks(txt, secP, secQ, '"nodes"'))

    for base, nm in ((A, "A"), (B, "B")):
        deny(f"anonymous GET P ({nm}) -> 401", "GET", base, f"/diagrams/{P}", 401)
        deny(f"nguoi la GET P ({nm}) -> 403", "GET", base, f"/diagrams/{P}", 403, tok=stranger)
        deny(f"token da thu hoi GET P ({nm}) -> khong 200", "GET", base, f"/diagrams/{P}", {401, 403, 404}, share=tr)
        deny(f"token P mo Q ({nm}) -> khong 200", "GET", base, f"/diagrams/{Q}", {401, 403, 404}, share=tv)
    deny("token da thu hoi qua /shares/{token} -> 404", "GET", B, f"/shares/{tr}", 404)
    deny("token VIEW PUT P -> 403", "PUT", B, f"/diagrams/{P}", 403, share=tv,
         json_body={"title": "x", "diagramType": "UML", "version": pv, "data": _marker("hack")})
    deny("token VIEW DELETE P -> 403", "DELETE", B, f"/diagrams/{P}", 403, share=tv)
    deny("token VIEW tao version -> 403", "POST", B, f"/diagrams/{P}/versions", 403, share=tv, json_body={"note": "x", "version": pv})
    deny("token VIEW xem danh sach share -> khong 200", "GET", B, f"/diagrams/{P}/shares", {401, 403}, share=tv)
    deny("token VIEW tao share -> khong 200/201", "POST", B, f"/diagrams/{P}/shares", {401, 403}, share=tv, json_body={"role": "edit"})
    deny("nguoi la PUT P -> 403", "PUT", A, f"/diagrams/{P}", 403, tok=stranger,
         json_body={"title": "x", "diagramType": "UML", "version": pv, "data": _marker("hack")})
    deny("nguoi la DELETE P -> 403", "DELETE", A, f"/diagrams/{P}", 403, tok=stranger)
    deny("anonymous PUT P -> 401", "PUT", A, f"/diagrams/{P}", 401,
         json_body={"title": "x", "diagramType": "UML", "version": pv, "data": _marker("hack")})
    deny("so do khong ton tai -> 404", "GET", A, f"/diagrams/{ZERO}", 404, tok=tok)
    deny("token gia -> khong 200", "GET", A, f"/diagrams/{P}", {401, 403, 404}, share="khong-co-token-nay")
    # sau toan bo cac cu thu: du lieu goc khong bi doi, chu so huu van doc dung
    st, b, _ = api.call("GET", B, f"/diagrams/{P}", tok=tok)
    _check(rows, mode, "sau tan cong: chu so huu doc P van dung va khong doi", True,
           st == 200 and secP in json.dumps(b.get("data")) and "hack" not in json.dumps(b.get("data")) and b["version"] == pv)
    # doi chung duong tich cuc: token hop le + so do cong khai van doc duoc (khong chan nham)
    st, _, _ = api.call("GET", B, f"/diagrams/{P}", share=tv)
    _check(rows, mode, "doi chung: token view hop le van doc P -> 200", 200, st)
    return rows


def run_authz_session(mode, which=("correctness", "security")):
    """Bat Redis (neu can) + 2 instance, chay cac bo test, don dep. Tra ve dict {ten: rows}."""
    reset_db(seed_template())
    redis, insts = None, []
    try:
        if mode in ("redis", "tiered"):
            redis = Redis()
            redis.start()
        insts = start_apps(mode, 2, BASE / "results" / "authz" / mode, redis.url if redis else None)
        bases = [i["api"] for i in insts]
        tok = login(1)
        out = {}
        if "correctness" in which:
            out["correctness"] = run_correctness(mode, bases, tok)
        if "security" in which:
            out["security"] = run_security(mode, bases, tok)
        # trong luc test, cache co that su duoc dung khong? (tranh pass vi cache tat)
        out["cache_counters"] = hit_stats(mode, cache_counters(insts))
        return out
    finally:
        stop_apps(insts)
        if redis:
            redis.rm()


# ============================================================ 4. chiu loi: dung / treo Redis giua luc tai
def retrying_get(sess, url, headers, rng, retry):
    """Chinh sach client: GET la idempotent => thu lai TOI DA 1 lan (sau 20-120 ms jitter) khi loi ket noi hoac 502/503/504.
    Tra ve (status, tong ms, thu-lan-dau-co-loi, co-thu-lai)."""
    t0 = time.perf_counter()
    r, rec = _call(sess, "GET", url, "get", headers=headers, timeout=10)
    first_bad = rec[1] == 0 or rec[1] in (502, 503, 504) or rec[1] >= 500
    if retry and first_bad:
        time.sleep(rng.uniform(0.02, 0.12))
        r, rec2 = _call(sess, "GET", url, "get", headers=headers, timeout=10)
        return rec2[1], (time.perf_counter() - t0) * 1000, first_bad, True
    return rec[1], (time.perf_counter() - t0) * 1000, first_bad, False


def timeline_load(insts, token, ids, threads, total_s, events, retry, zipf_s=1.0, seed=7):
    """Tai Z nhe tu `threads` luong trong tien trinh nay; `events` = [(t_giay, ten, ham)] chay o luong chinh.
    Tra ve list (t, status, ms, first_bad, retried) va moc thoi gian cac su kien."""
    cum = zipf_cum(len(ids), zipf_s)
    h = _hdr(token)
    recs, lock = [], threading.Lock()
    stop = threading.Event()
    t0 = time.time()

    def run(k):
        rng = random.Random(seed * 100 + k)
        sess = Client()
        rr = k
        local = []
        while not stop.is_set():
            base = insts[rr % len(insts)]["api"]
            rr += 1
            did = ids[min(bisect.bisect_left(cum, rng.random() * cum[-1]), len(ids) - 1)]
            ts = time.time() - t0
            st, ms, fb, rt = retrying_get(sess, f"{base}/diagrams/{did}", h, rng, retry)
            local.append((ts, st, ms, fb, rt))
        with lock:
            recs.extend(local)

    ths = [threading.Thread(target=run, args=(k,), daemon=True) for k in range(threads)]
    for t in ths:
        t.start()
    marks = []
    for te, name, fn in sorted(events, key=lambda e: e[0]):
        time.sleep(max(te - (time.time() - t0), 0))
        marks.append((time.time() - t0, name))
        fn()
    time.sleep(max(total_s - (time.time() - t0), 0))
    stop.set()
    for t in ths:
        t.join(timeout=30)
    return sorted(recs), marks


def run_resilience(mode, fault, retry=True, timeout="500ms"):
    """fault: 'none' | 'stop' (docker stop roi start lai) | 'pause' (docker pause roi unpause = Redis cham/ket).
    2 instance, tai Z, cache nong truoc khi gay loi. Tra ve dict gom timeline va cac moc."""
    L = CFG["resil"]
    reset_db(seed_template())
    redis, insts = None, []
    try:
        if mode in ("redis", "tiered"):
            redis = Redis()
            redis.start()
        insts = start_apps(mode, 2, BASE / "results" / "resil" / f"{mode}_{fault}", redis.url if redis else None,
                           extra={"APP_CACHE_REDIS_TIMEOUT": timeout})
        ids = seed_ids()
        tok = login(1)
        ctx = make_ctx(insts, tok, ids)
        measure("Z", ctx, 8, insts, redis, 0, L["prewarm_s"], mode)      # lam nong cache
        tok = login(1)
        t_fault, t_heal, total = L["pre_s"], L["pre_s"] + L["fault_s"], L["pre_s"] + L["fault_s"] + L["post_s"]
        events = []
        if redis and fault == "stop":
            events = [(t_fault, "redis stop", redis.stop), (t_heal, "redis start", redis.restart)]
        elif redis and fault == "pause":
            events = [(t_fault, "redis pause", redis.pause), (t_heal, "redis unpause", redis.unpause)]
        c0 = cache_counters(insts)
        snap = {}
        # counter ngay sau khi Redis duoc bat lai: hieu (cuoi - snap) chi gom luot hoi SAU hoi phuc
        events.append((t_heal + 1.0, "snapshot counter", lambda: snap.update(c=cache_counters(insts))))
        recs, marks = timeline_load(insts, tok, ids, L["threads"], total, events, retry)
        c1 = cache_counters(insts)
        return {"mode": mode, "fault": fault, "retry": retry, "timeout": timeout, "recs": recs, "marks": marks,
                "t_fault": t_fault, "t_heal": t_heal, "total": total, "counters": hit_stats(mode, _delta(c0, c1)),
                "counters_post": hit_stats(mode, _delta(snap.get("c", c1), c1)),
                "counters_raw": {f"{k[0]}|{k[1]}|{k[2]}": v for k, v in _delta(c0, c1).items()}}
    finally:
        stop_apps(insts)
        if redis:
            redis.rm()
