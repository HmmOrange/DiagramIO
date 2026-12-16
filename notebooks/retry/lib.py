"""Thu vien thu retry + idempotency o muc API cho DiagramIO.

Bo cuc (khop cac phan cua notebook):
  A. Build + setup : resolve_commit, build, start_pg, start_app (nhieu replica), Cluster (Nginx + replica)
  B. Test T1..T5   : moi test tra ve cac dong bang (rows) + cac cong (checks) va ghi vao results/results.jsonl
  C. Bao cao       : doc results.jsonl (xem report.py)
May tao tai la Python thuan (threading + requests), khong can k6: cac test nay do HANH VI (dung/sai, trung lap),
khong do thong luong toi da.
"""
import json
import os
import pathlib
import random
import shutil
import signal
import statistics
import subprocess
import threading
import time
import uuid
from collections import Counter

import requests

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/retry"))
PG_CONTAINER = "diagramio_retry_pg"
NGINX_CONTAINER = "diagramio_retry_gw"
PASSWORD = "Retry#12345"
CFG, APPS, STATE = {}, {}, {"stamp": time.strftime("%Y%m%d-%H%M%S")}

# app chay voi gioi han auth rat cao: cac test khac khong bi 429 chen ngang (T5 tu dat gioi han rieng)
OPEN_LIMITS = ["--app.rate-limit.auth.login.ip-limit=100000", "--app.rate-limit.auth.login.principal-limit=100000",
               "--app.rate-limit.auth.register.ip-limit=100000", "--app.rate-limit.auth.register.principal-limit=100000",
               "--app.rate-limit.auth.refresh.ip-limit=100000", "--app.rate-limit.auth.refresh.principal-limit=100000"]


def load_cfg():
    global CFG
    CFG = json.loads((BASE / "config.json").read_text())
    return CFG


if (BASE / "config.json").exists():
    load_cfg()


def stamp():
    return STATE["stamp"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def sh(cmd, check=True, timeout=None, quiet=False, tail=3000, cwd=None):
    r = subprocess.run(cmd, shell=True, text=True, capture_output=True, timeout=timeout, executable="/bin/bash", cwd=cwd)
    out = (r.stdout + r.stderr).strip()
    if out and not quiet:
        print(out[-tail:])
    if check and r.returncode:
        raise RuntimeError(f"LOI ({r.returncode}): {cmd}\n{out[-2000:]}")
    return out


# =============================================================== ghi ket qua
def record(test, kind, **data):
    """kind: row (dong bang) | check (cong dat/khong dat) | series (chuoi cho bieu do)."""
    (BASE / "results").mkdir(parents=True, exist_ok=True)
    with (BASE / "results" / "results.jsonl").open("a") as f:
        f.write(json.dumps({"stamp": stamp(), "test": test, "kind": kind, "data": data}, ensure_ascii=False, default=str) + "\n")


def check(test, name, ok, detail="", gate=True):
    """gate=True: sai thi test FAIL. gate=False: chi la quan sat (ghi nhan hanh vi that cua API)."""
    record(test, "check", name=name, ok=bool(ok), detail=str(detail), gate=gate)
    tag = ("PASS" if ok else "FAIL") if gate else ("OK  " if ok else "INFO")
    log(f"[{test}] {tag} {name} — {detail}")
    return bool(ok)


# =============================================================== A1. git + build
def repo():
    return BASE / "work" / "_repo"


def git(*args, check=True):
    r = subprocess.run(["git", "-C", str(repo()), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def resolve_commit(ref):
    """Doi ref -> sha. Chi nhan commit la to tien cua origin/main (neu require_main)."""
    url = CFG["repo_url"]
    if not (repo() / ".git").exists() and not (repo() / "HEAD").exists():
        repo().parent.mkdir(parents=True, exist_ok=True)
        sh(f"git clone -q {url} {repo()}", timeout=900)
    else:
        git("fetch", "-q", "--all", check=False)
    ref = (ref or "").strip()
    if not ref:
        raise ValueError("Chua nhap COMMIT")
    try:
        sha = git("rev-parse", "--verify", f"{ref}^{{commit}}")
    except RuntimeError:
        raise ValueError(f"Khong tim thay commit '{ref}' trong {url} (da push/merge chua?)")
    if CFG.get("require_main", True):
        if subprocess.run(["git", "-C", str(repo()), "merge-base", "--is-ancestor", sha, "origin/main"]).returncode:
            raise ValueError(f"Commit {sha[:7]} KHONG nam tren origin/main. Merge vao main truoc (hoac REQUIRE_MAIN=False de thu).")
    f = git("log", "-1", "--format=%h%x1f%ad%x1f%an%x1f%s", "--date=short", sha).split("\x1f")
    return {"sha": sha, "short": f[0], "date": f[1], "author": f[2], "subject": f[3]}


def jar():
    return BASE / "work" / "app.jar"


def src_dir():
    return BASE / "work" / "src"


def build(sha, force=False):
    key = BASE / "work" / "app.sha"
    if not force and jar().exists() and key.exists() and key.read_text() == sha and src_dir().exists():
        log(f"dung lai jar da build ({sha[:7]})")
        return
    wt = src_dir()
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
    shutil.copy(jars[0], jar())
    key.write_text(sha)
    log(f"build xong {time.time() - t0:.0f}s ({sha[:7]})")


# =============================================================== A2. postgres + app
def psql(sql, db="postgres", check=True):
    p = CFG["pg"]
    if p["mode"] == "docker":
        cmd = ["docker", "exec", "-i", PG_CONTAINER, "psql", "-U", p["user"], "-d", db, "-v", "ON_ERROR_STOP=1", "-qAtc", sql]
    else:
        cmd = ["psql", "-h", "localhost", "-p", str(p["port"]), "-U", p["user"], "-d", db, "-v", "ON_ERROR_STOP=1", "-qAtc", sql]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"psql loi: {sql[:200]}\n{r.stderr}")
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


def reset_db():
    db = CFG["pg"]["db"]
    psql(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
    psql(f'CREATE DATABASE "{db}"')


def url_of(port):
    return f"http://127.0.0.1:{port}/api/v1"


def start_app(name, port, args=(), java_opts=None):
    """Bat 1 replica app tren `port` (DB dung chung). Doi /health. Tra ve base URL."""
    p = CFG["pg"]
    env = dict(os.environ)
    env.update({"SPRING_DATASOURCE_URL": f"jdbc:postgresql://localhost:{p['port']}/{p['db']}",
                "SPRING_DATASOURCE_USERNAME": p["user"], "SPRING_DATASOURCE_PASSWORD": p["password"],
                "JWT_SECRET": "retry-secret-" + "x" * 48})
    (BASE / "logs").mkdir(parents=True, exist_ok=True)
    cmd = ["java", *(java_opts or CFG["app"]["java_opts"]), "-jar", str(jar()), f"--server.port={port}",
           f"--management.server.port={port + 1000}", "--server.address=127.0.0.1", *args]
    proc = subprocess.Popen(cmd, env=env, stdout=open(BASE / "logs" / f"{name}.log", "w"), stderr=subprocess.STDOUT,
                            cwd=str(BASE / "work"))
    t0 = time.time()
    while time.time() - t0 < 240:
        if proc.poll() is not None:
            raise RuntimeError(f"app {name} thoat som (code {proc.returncode}); xem {BASE}/logs/{name}.log")
        try:
            if requests.get(url_of(port) + "/health", timeout=2).status_code == 200:
                break
        except requests.RequestException:
            pass
        time.sleep(0.4)
    else:
        proc.kill()
        raise TimeoutError(f"app {name} khong len sau 240s")
    APPS[name] = {"proc": proc, "port": port, "t_up": time.time() - t0}
    log(f"app {name} :{port} san sang sau {time.time() - t0:.0f}s")
    return url_of(port)


def stop_app(name, kill=False, wait=60):
    a = APPS.pop(name, None)
    if not a:
        return None
    proc = a["proc"]
    if proc.poll() is None:
        proc.send_signal(signal.SIGKILL if kill else signal.SIGTERM)
        try:
            proc.wait(wait)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    return proc.returncode


def stop_all():
    for n in list(APPS):
        stop_app(n)
    stop_nginx()


def fresh_app(name="main", port=None, args=OPEN_LIMITS):
    """DB moi + 1 app. Dung cho T1, T2, T4 (rate limit mo rong)."""
    stop_all()
    reset_db()
    return start_app(name, port or CFG["app"]["port"], args)


# =============================================================== HTTP + helper API
_tl = threading.local()


class R:
    """Ket qua 1 request. status=0: timeout/loi mang (client khong biet server da xu ly hay chua)."""
    __slots__ = ("status", "json", "headers", "ms", "err", "t")

    def __init__(self, status, js, headers, ms, err, t):
        self.status, self.json, self.headers, self.ms, self.err, self.t = status, js, headers, ms, err, t

    @property
    def ambiguous(self):          # ket qua khong ro: co the server da ap dung roi
        return self.status == 0 or self.status >= 500

    def __repr__(self):
        return f"R({self.status}, {self.ms:.0f}ms{', ' + self.err if self.err else ''})"


def call(method, url, token=None, share=None, body=None, timeout=30):
    s = getattr(_tl, "s", None)
    if s is None:
        s = _tl.s = requests.Session()
    h = {"Connection": "close"}        # moi request 1 ket noi: tranh ket noi keep-alive cu bi dong giua chung (loi mang gia)
    if token:
        h["Authorization"] = "Bearer " + token
    if share:
        h["X-Share-Token"] = share
    t = time.time()
    t0 = time.perf_counter()
    try:
        r = s.request(method, url, headers=h, json=body, timeout=timeout)
        try:
            js = r.json()
        except ValueError:
            js = None
        return R(r.status_code, js, r.headers, (time.perf_counter() - t0) * 1000, None, t)
    except requests.RequestException as e:
        return R(0, None, {}, (time.perf_counter() - t0) * 1000, f"{type(e).__name__}: {str(e)[:160]}", t)


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q / 100
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def new_user(base):
    name = "u" + uuid.uuid4().hex[:12]
    email = f"{name}@retry.local"
    r = call("POST", base + "/auth/register", body={"username": name, "email": email, "password": PASSWORD})
    assert r.status in (200, 201), f"register: {r} {r.json}"
    r = call("POST", base + "/auth/login", body={"email": email, "password": PASSWORD})
    assert r.status == 200, f"login: {r} {r.json}"
    return {"email": email, "password": PASSWORD, "token": r.json["accessToken"], "refresh": r.json["refreshToken"]}


def new_diagram(base, token, nodes=None):
    r = call("POST", base + "/diagrams", token, body={"title": "retry", "diagramType": "UML"})
    assert r.status in (200, 201), f"create diagram: {r} {r.json}"
    did, v = r.json["id"], r.json["version"]
    if nodes:
        p = put_d(base, token, did, v, nodes)
        assert p.status == 200, p
        v = p.json["version"]
    return did, v


def new_edit_link(base, token, did):
    r = call("POST", f"{base}/diagrams/{did}/shares", token, body={"role": "edit"})
    assert r.status in (200, 201), f"share: {r} {r.json}"
    return r.json["shareToken"]


def get_d(base, did, token=None, share=None, timeout=30):
    return call("GET", f"{base}/diagrams/{did}", token, share, timeout=timeout)


def put_d(base, token, did, version, nodes, share=None, timeout=30):
    body = {"title": "retry", "diagramType": "UML", "version": version, "data": {"nodes": nodes, "edges": []}}
    return call("PUT", f"{base}/diagrams/{did}", token, share, body, timeout)


def nodes_of(r):
    return list((r.json or {}).get("data", {}).get("nodes", []))


def post_version(base, token, did, note, version=None, share=None, timeout=30):
    body = {"note": note}
    if version is not None:
        body["version"] = version
    return call("POST", f"{base}/diagrams/{did}/versions", token, share, body, timeout)


def restore(base, token, did, vid, timeout=30):
    return call("POST", f"{base}/diagrams/{did}/versions/{vid}/restore", token, timeout=timeout)


def list_versions(base, token, did, share=None):
    """Tat ca snapshot (moi nhat truoc), di qua tung trang 100."""
    out, page = [], 0
    while True:
        r = call("GET", f"{base}/diagrams/{did}/versions?page={page}&size=100", token, share)
        assert r.status == 200, f"list versions: {r}"
        out += r.json
        if len(r.json) < 100:
            return out
        page += 1


def version_data(base, token, did, vid):
    r = call("GET", f"{base}/diagrams/{did}/versions/{vid}", token)
    assert r.status == 200, r
    return r.json["data"]


def same_json(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def retry_after(r):
    try:
        return int(r.headers.get("Retry-After"))
    except (TypeError, ValueError):
        return None


# =============================================================== T1. PUT 409: chien luoc retry
def t1_run(base, strategy, N, intents, think_ms, max_attempts, bo_base_ms, bo_cap_ms, seed):
    """N editor cung sua 1 diagram nong. Moi editor thuc hien `intents` lan sua (mot lan sua = GET -> nghi -> PUT).
    none: 409 thi bo; immediate: GET + PUT lai ngay; expo: backoff mu + full jitter. Gioi han max_attempts lan PUT."""
    owner = new_user(base)
    did, v0 = new_diagram(base, owner["token"], nodes=[{"id": "seed"}])
    link = new_edit_link(base, owner["token"], did)
    lock = threading.Lock()
    acks, intents_log, other = [], [], []
    cnt = Counter()

    def editor(i):
        rnd = random.Random(seed * 1000 + i)
        tok, sh_ = (owner["token"], None) if i % 4 == 0 else (None, link)     # 3/4 sua qua link edit, 1/4 la owner
        for k in range(intents):
            marker, t0, attempts, done = f"{i}-{k}", time.perf_counter(), 0, False
            while attempts < max_attempts:
                attempts += 1
                g = get_d(base, did, tok, sh_)
                with lock:
                    cnt["get"] += 1
                if g.status != 200:
                    with lock:
                        other.append(("GET", g.status))
                    break
                sent_v = g.json["version"]
                if attempts == 1 and think_ms:
                    time.sleep(think_ms * (0.5 + rnd.random()) / 1000)             # nguoi dung dang sua
                p = put_d(base, tok, did, sent_v, nodes_of(g) + [{"id": marker, "basedOn": sent_v}], sh_)
                with lock:
                    cnt["put"] += 1
                    cnt[f"put_{p.status}"] += 1
                    put_ms.append(p.ms)
                if p.status == 200:
                    with lock:
                        acks.append((marker, sent_v, p.json["version"]))
                    done = True
                    break
                if p.status != 409:
                    with lock:
                        other.append(("PUT", p.status))
                    break
                if strategy == "none":
                    break
                if strategy == "expo":
                    time.sleep(rnd.uniform(0, min(bo_cap_ms, bo_base_ms * 2 ** (attempts - 1))) / 1000)
            with lock:
                intents_log.append({"ok": done, "attempts": attempts, "ms": (time.perf_counter() - t0) * 1000})

    put_ms = []
    t0 = time.perf_counter()
    ths = [threading.Thread(target=editor, args=(i,)) for i in range(N)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    wall = time.perf_counter() - t0

    # ---- kiem tra toan ven: ket qua cuoi phai khop dung tap cac ghi da duoc 2xx ----
    final = get_d(base, did, owner["token"])
    final_ids = {n["id"] for n in nodes_of(final)} - {"seed"}
    acked_ids = {a[0] for a in acks}
    vers = sorted(a[2] for a in acks)
    n_ok = len(acks)
    total_intents = N * intents
    ok_ints = [x for x in intents_log if x["ok"]]
    n5xx = sum(v for k, v in cnt.items() if k.startswith("put_5"))
    row = {
        "strategy": strategy, "N": N, "intents": total_intents, "max_attempts": max_attempts,
        "success_rate": len(ok_ints) / total_intents, "saves_ok": n_ok,
        "attempts_mean": statistics.fmean(x["attempts"] for x in intents_log),
        "attempts_max": max(x["attempts"] for x in intents_log),
        "put_total": cnt["put"], "put_409": cnt["put_409"], "get_total": cnt["get"],
        "requests_total": cnt["put"] + cnt["get"],
        "requests_per_save": (cnt["put"] + cnt["get"]) / max(1, n_ok),
        "extra_requests": cnt["put"] + cnt["get"] - 2 * total_intents,
        "save_p50_ms": pct([x["ms"] for x in intents_log if x["ok"]], 50), "save_p95_ms": pct([x["ms"] for x in intents_log if x["ok"]], 95),
        "put_p95_ms": pct(put_ms, 95), "wall_s": wall, "goodput": n_ok / wall,
        "lost_updates": len(acked_ids - final_ids), "phantom_writes": len(final_ids - acked_ids),
        "version_final": final.json["version"], "version_expected": v0 + n_ok,
        "version_once_per_2xx": final.json["version"] == v0 + n_ok and vers == list(range(v0 + 1, v0 + n_ok + 1)),
        "bad_version_bump": sum(1 for a in acks if a[2] != a[1] + 1),
        "http_5xx": n5xx, "other_status": len(other),
    }
    return row


def run_t1():
    c = CFG["t1"]
    base = url_of(APPS["main"]["port"])
    log(f"[T1] PUT 409 retry: N={c['N_list']}, intents/editor={c['intents']}, think~{c['think_ms']}ms, toi da {c['max_attempts']} lan, reps={c['reps']}")
    rows = []
    for rep in range(c["reps"]):
        for N in c["N_list"]:
            order = ["none", "immediate", "expo"]
            random.Random(rep * 31 + N).shuffle(order)               # doi thu tu de bot thien lech do nhiet
            for strat in order:
                r = t1_run(base, strat, N, c["intents"], c["think_ms"], 1 if strat == "none" else c["max_attempts"],
                           c["backoff_base_ms"], c["backoff_cap_ms"], rep * 7 + N)
                r["rep"] = rep
                rows.append(r)
                record("T1", "row", **r)
                log(f"[T1] rep{rep} N={N:>2} {strat:9s} success={r['success_rate']:.0%} attempts={r['attempts_mean']:.2f} "
                    f"409={r['put_409']} req/save={r['requests_per_save']:.2f} save_p95={r['save_p95_ms'] or 0:.0f}ms "
                    f"lost={r['lost_updates']} dup_ver={'OK' if r['version_once_per_2xx'] else 'SAI'}")
    ok = True
    ok &= check("T1", "khong mat cap nhat (du lieu cuoi == dung tap ghi da 2xx)", all(r["lost_updates"] == 0 and r["phantom_writes"] == 0 for r in rows),
                f"lost={sum(r['lost_updates'] for r in rows)}, phantom={sum(r['phantom_writes'] for r in rows)} / {len(rows)} lan chay")
    ok &= check("T1", "version tang dung 1 lan cho moi 2xx (v_cuoi = v_dau + so 2xx, moi 2xx tra v_gui + 1)",
                all(r["version_once_per_2xx"] and r["bad_version_bump"] == 0 for r in rows), f"{sum(r['version_once_per_2xx'] for r in rows)}/{len(rows)} lan chay")
    ok &= check("T1", "khong co 5xx / trang thai la", all(r["http_5xx"] == 0 and r["other_status"] == 0 for r in rows),
                f"5xx={sum(r['http_5xx'] for r in rows)}, la={sum(r['other_status'] for r in rows)}")
    ok &= check("T1", f"so lan PUT cho moi lan sua <= {c['max_attempts']} (retry co gioi han)", all(r["attempts_max"] <= max(1, c["max_attempts"]) for r in rows),
                f"max={max(r['attempts_max'] for r in rows)}")

    def med(strat, key):
        xs = [r[key] for r in rows if r["strategy"] == strat and r["N"] == max(c["N_list"])]
        return statistics.median(xs)
    s_none, s_imm, s_exp = (med(s, "success_rate") for s in ("none", "immediate", "expo"))
    ok &= check("T1", "retry co ich: ti le luu thanh cong (expo) >= khong retry", s_exp >= s_none,
                f"N={max(c['N_list'])}: none={s_none:.0%}, immediate={s_imm:.0%}, expo={s_exp:.0%}")
    check("T1", "khuech dai request: expo <= immediate (so request / lan luu)", med("expo", "requests_per_save") <= med("immediate", "requests_per_save") * 1.05,
          f"immediate={med('immediate', 'requests_per_save'):.2f}, expo={med('expo', 'requests_per_save'):.2f} (quan sat, khong gate)", gate=False)
    return ok


# =============================================================== T2. idempotency: POST /versions va restore
def _count(snaps, note):
    return sum(1 for s in snaps if s["note"] == note)


def run_t2():
    base = url_of(APPS["main"]["port"])
    u = new_user(base)
    tok = u["token"]
    rows = []

    def row(scn, retry, expect, observed, verdict, exp_n=None, obs_n=None, **kw):
        """exp_n/obs_n: so snapshot/backup tao ra cho MOT thao tac logic (de ve bieu do)."""
        r = {"scenario": scn, "retry": retry, "ky_vong_ly_tuong": expect, "quan_sat": observed, "ket_luan": verdict,
             "exp_n": exp_n, "obs_n": obs_n, **kw}
        rows.append(r)
        record("T2", "row", **r)
        log(f"[T2] {scn:48s} | {retry:22s} | ly tuong={expect} quan sat={observed} -> {verdict}")

    # ---- A. POST /versions, retry mu (mat response) ----
    did, v = new_diagram(base, tok, [{"id": "a"}])
    post_version(base, tok, did, "naive")                       # lan 1: server ap dung, client mat response
    post_version(base, tok, did, "naive")                       # lan 2: client thu lai y het
    n_naive = _count(list_versions(base, tok, did), "naive")
    row("A1 POST /versions mat response", "thu lai y het", 1, n_naive, "TRUNG LAP (API khong co idempotency key)" if n_naive > 1 else "khong trung", 1, n_naive)

    did, v = new_diagram(base, tok, [{"id": "a"}])
    r1 = post_version(base, tok, did, "guarded", version=v)
    r2 = post_version(base, tok, did, "guarded", version=v)     # cung `version` da gui
    n_g = _count(list_versions(base, tok, did), "guarded")
    row("A2 POST /versions kem `version` (guard), mat response", "thu lai y het", 1, n_g,
        f"TRUNG LAP: lan 2 van tra {r2.status} (snapshot khong lam doi version cua so do nen guard khong chan)" if n_g > 1 else "khong trung", 1, n_g)
    p = put_d(base, tok, did, v, [{"id": "b"}])                 # nguoi khac sua chen -> guard phai chan snapshot cu
    r3 = post_version(base, tok, did, "stale", version=v)
    row("A3 POST /versions kem `version` cu (da co nguoi sua)", "-", "409", r3.status, "guard dung cho viec sua chen" if r3.status == 409 else "SAI")
    guard_stale_ok = (p.status == 200 and r3.status == 409)

    # ---- B. cach an toan cho POST /versions: ghi chu mang token do client sinh, mat response thi tra danh sach de kiem ----
    def safe_create(did, applied_before_loss):
        token = "op:" + uuid.uuid4().hex
        if applied_before_loss:
            post_version(base, tok, did, token)                 # server da ap dung, response bi mat
        # client khong biet ket qua: tra danh sach, tim token roi moi quyet dinh co gui lai khong
        found = [s for s in list_versions(base, tok, did) if s["note"] == token]
        retried = False
        if not found:
            retried = True
            r = post_version(base, tok, did, token)
            assert r.status == 201, r
        return token, retried

    did, v = new_diagram(base, tok, [{"id": "a"}])
    t1_, ret1 = safe_create(did, True)
    t2_, ret2 = safe_create(did, False)
    snaps = list_versions(base, tok, did)
    c1, c2 = _count(snaps, t1_), _count(snaps, t2_)
    row("B1 POST /versions: server da ap dung, mat response", "doc GET /versions roi quyet dinh", 1, c1, "dung 1 (khong gui lai)" if c1 == 1 and not ret1 else "SAI", 1, c1)
    row("B2 POST /versions: yeu cau chua toi server", "doc GET /versions roi quyet dinh", 1, c2, "dung 1 (gui lai 1 lan)" if c2 == 1 and ret2 else "SAI", 1, c2)
    safe_create_ok = c1 == 1 and c2 == 1 and not ret1 and ret2

    # ---- B3. 6 client cung luc, moi client mat response roi tu hoi lai: so thu tu snapshot lien tuc, moi token dung 1 ----
    did, v = new_diagram(base, tok, [{"id": "a"}])
    toks, errs = [], []

    def worker(i):
        try:
            toks.append(safe_create(did, i % 2 == 0)[0])
        except Exception as e:                                  # noqa: BLE001
            errs.append(repr(e))
    ths = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    snaps = list_versions(base, tok, did)
    nums = sorted(s["versionNumber"] for s in snaps)
    per = [_count(snaps, t) for t in toks]
    concurrency_ok = not errs and per == [1] * 6 and nums == list(range(1, 7))
    row("B3 6 client cung luc, mot nua mat response", "doc GET /versions roi quyet dinh", "6 token x 1", f"{sorted(per)}, so thu tu {nums}",
        "dung (so thu tu lien tuc, khong trung)" if concurrency_ok else "SAI", 1, max(per) if per else 0)

    # ---- C. restore: retry mu ----
    D1, D2, D3 = [{"id": "d1"}], [{"id": "d2"}], [{"id": "d3"}]

    def setup_restore():
        did, v = new_diagram(base, tok, D1)
        s1 = post_version(base, tok, did, "S1", version=v).json["id"]      # snapshot S1 = D1
        p = put_d(base, tok, did, v, D2)                                     # hien tai = D2
        return did, p.json["version"], s1

    def backups(did):
        return [s for s in list_versions(base, tok, did) if s["note"].startswith("Auto backup before restoring")]

    did, v2, s1 = setup_restore()
    restore(base, tok, did, s1)                                 # response bi mat
    restore(base, tok, did, s1)                                 # thu lai y het
    d = get_d(base, did, tok)
    bk = backups(did)
    bk_data = [version_data(base, tok, did, b["id"]) for b in bk]
    d2_saved = any(same_json(x, {"nodes": D2, "edges": []}) for x in bk_data)
    row("C1 restore mat response", "thu lai y het", "1 backup, version +1", f"{len(bk)} backup, version +{d.json['version'] - v2}",
        "TRUNG LAP backup (an toan du lieu, them rac)" if len(bk) > 1 else "khong trung", exp_n=1, obs_n=len(bk),
        data_ok=same_json(d.json["data"], {"nodes": D1, "edges": []}), d2_recoverable=d2_saved)
    naive_restore_no_loss = same_json(d.json["data"], {"nodes": D1, "edges": []}) and d2_saved

    did, v2, s1 = setup_restore()
    restore(base, tok, did, s1)                                 # response bi mat
    pv = get_d(base, did, tok).json["version"]
    put_d(base, tok, did, pv, D3)                               # nguoi khac sua sau restore (D3)
    restore(base, tok, did, s1)                                 # client thu lai mu
    d = get_d(base, did, tok)
    bk_data = [version_data(base, tok, did, b["id"]) for b in backups(did)]
    d3_saved = any(same_json(x, {"nodes": D3, "edges": []}) for x in bk_data)
    reverted = same_json(d.json["data"], {"nodes": D1, "edges": []})
    row("C2 restore mat response + nguoi khac sua chen", "thu lai y het", "khong ghi de D3", "D3 bi ghi de" if reverted else "D3 con",
        "NGUY HIEM: hoan tac im lang cong viec cua nguoi khac" + (", nhung D3 con trong backup" if d3_saved else ", va D3 MAT"), d3_recoverable=d3_saved)
    naive_conflict_no_loss = d3_saved

    # ---- D. restore: cach an toan = ghi lai (version, data) truoc, mat response thi doc lai so sanh ----
    def safe_restore(did, sid, mode):
        """mode: applied (server da ap dung, mat response) | dropped (request khong toi) | raced (da ap dung + nguoi khac sua tiep)."""
        pre = get_d(base, did, tok).json
        target = version_data(base, tok, did, sid)
        if mode in ("applied", "raced"):
            restore(base, tok, did, sid)
        if mode == "raced":
            put_d(base, tok, did, pre["version"] + 1, D3)
        now = get_d(base, did, tok).json
        if now["version"] == pre["version"]:
            action = "gui lai"
            assert restore(base, tok, did, sid).status == 200
        elif now["version"] == pre["version"] + 1 and same_json(now["data"], target):
            action = "da ap dung, khong gui lai"
        else:
            action = "dung lai, bao nguoi dung (co thay doi khac)"
        return action

    safe_ok = True
    for mode, want_action, want_backup in (("applied", "da ap dung, khong gui lai", 1), ("dropped", "gui lai", 1),
                                           ("raced", "dung lai, bao nguoi dung (co thay doi khac)", 1)):
        did, v2, s1 = setup_restore()
        action = safe_restore(did, s1, mode)
        d = get_d(base, did, tok).json
        nb = len(backups(did))
        ok = action == want_action and nb == want_backup
        if mode == "raced":
            ok = ok and same_json(d["data"], {"nodes": D3, "edges": []})      # khong ghi de D3
        safe_ok &= ok
        row(f"D {mode:8s} restore an toan", "so sanh version+data truoc khi thu lai", f"{want_backup} backup, {want_action}",
            f"{nb} backup, {action}", "dung" if ok else "SAI", 1, nb)

    # ---- E. snapshot bat bien ----
    did, v2, s1 = setup_restore()
    before = version_data(base, tok, did, s1)
    restore(base, tok, did, s1)
    restore(base, tok, did, s1)
    put_d(base, tok, did, get_d(base, did, tok).json["version"], D3)
    immutable = same_json(before, version_data(base, tok, did, s1)) and same_json(before, {"nodes": D1, "edges": []})
    row("E snapshot S1 sau nhieu restore/PUT", "-", "khong doi", "khong doi" if immutable else "DA DOI", "bat bien" if immutable else "SAI")

    ok = True
    ok &= check("T2", "khong mat du lieu khi client retry mu (moi trang thai da ack con trong hien tai hoac snapshot)", naive_restore_no_loss and naive_conflict_no_loss,
                f"C1 d2_recoverable={naive_restore_no_loss}, C2 d3_recoverable={naive_conflict_no_loss}")
    ok &= check("T2", "restore an toan: dung 1 backup, khong ghi de nguoi khac, 3 tinh huong (da ap dung / khong toi / bi sua chen)", safe_ok, "xem bang D")
    ok &= check("T2", "tao snapshot an toan: dung 1 snapshot moi token, ke ca 6 client cung luc", safe_create_ok and concurrency_ok, "xem bang B")
    ok &= check("T2", "snapshot bat bien sau retry/restore", immutable, "")
    ok &= check("T2", "guard `version` chan snapshot khi co nguoi sua chen (409)", guard_stale_ok, "A3")
    check("T2", "[phat hien] POST /versions retry mu tao snapshot trung", n_naive > 1, f"quan sat {n_naive} snapshot trung ghi chu — hanh vi API that, khong co idempotency key (gate=False)", gate=False)
    check("T2", "[phat hien] POST /versions kem `version` KHONG chong trung khi retry", n_g > 1,
          f"quan sat {n_g} snapshot; guard chi chan khi so do bi sua, khong chan lap lai (gate=False)", gate=False)
    check("T2", "[phat hien] restore retry mu tao backup trung va co the hoan tac cong viec nguoi khac", len(bk) > 1 and reverted,
          "du lieu khong mat vi luon co backup, nhung gay nhieu va hoan tac im lang (gate=False)", gate=False)
    return ok


# =============================================================== T4. refresh token retry
def run_t4():
    base = url_of(APPS["main"]["port"])
    steps = []

    def step(name, r, expect):
        s = {"step": name, "status": r.status, "expect": expect, "ok": r.status == expect}
        steps.append(s)
        record("T4", "row", **s)
        log(f"[T4] {name:62s} -> {r.status} (ky vong {expect}) {'OK' if s['ok'] else 'SAI'}")
        return r

    u = new_user(base)
    rt0 = u["refresh"]
    rf = lambda t: call("POST", base + "/auth/refresh-token", body={"refreshToken": t})
    # 1. refresh lan 1 thanh cong, client mat response (khong luu rt1)
    r1 = step("refresh(rt0) lan 1 — thanh cong, client MAT response", rf(rt0), 200)
    rt1 = r1.json["refreshToken"]
    # 2. thu lai bang rt0: rotation da thu hoi rt0
    r2 = step("refresh(rt0) thu lai sau khi mat response", rf(rt0), 401)
    err_shape = bool(r2.json) and {"status", "message"} <= set(r2.json)
    # 3. cach dung dung: 401 -> dang nhap lai
    r3 = step("login lai bang email/mat khau (cach dung)", call("POST", base + "/auth/login", body={"email": u["email"], "password": PASSWORD}), 200)
    rt2 = r3.json["refreshToken"]
    me = step("access token moi dung duoc (GET /users/me)", call("GET", base + "/users/me", r3.json["accessToken"]), 200)
    r4 = step("refresh(rt moi) sau khi dang nhap lai", rf(rt2), 200)
    # 4. rt1 (token bi mat) van con hieu luc o server den het han: quan sat
    r5 = rf(rt1)
    orphan_active = r5.status == 200
    log(f"[T4] token 'mat' rt1 sau khi dang nhap lai: refresh -> {r5.status} ({'con hieu luc: mo cua so ton tai cho token mo coi' if orphan_active else 'da bi thu hoi'})")
    record("T4", "row", step="[quan sat] refresh(rt1 'mat') sau khi dang nhap lai", status=r5.status, expect="-", ok=True)
    # 5. logout roi refresh
    u2 = new_user(base)
    step("logout(rt)", call("POST", base + "/auth/logout", u2["token"], body={"refreshToken": u2["refresh"]}), 204)
    step("refresh(rt) sau logout", rf(u2["refresh"]), 401)
    # 6. nhieu tab/luong cung refresh 1 token (khong single-flight)
    u3 = new_user(base)
    res = []
    start = threading.Barrier(8)

    def go():
        start.wait()
        res.append(rf(u3["refresh"]).status)
    ths = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    cs = Counter(res)
    record("T4", "row", step="8 luong cung refresh 1 token (khong single-flight)", status=dict(cs), expect="1x200 + 7x401", ok=cs == Counter({200: 1, 401: 7}))
    log(f"[T4] 8 luong cung refresh 1 token: {dict(cs)}")
    # 7. single-flight o client: 8 luong dung chung 1 loi goi
    u4 = new_user(base)
    lock, state, calls_made, outs = threading.Lock(), {"pair": None}, [], []

    def single_flight(stale):
        with lock:
            if state["pair"] is None or state["pair"]["old"] != stale:
                r = rf(stale)
                calls_made.append(r.status)
                state["pair"] = {"old": stale, "new": r.json["refreshToken"] if r.status == 200 else None}
            return state["pair"]["new"]
    ths = [threading.Thread(target=lambda: outs.append(single_flight(u4["refresh"]))) for _ in range(8)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    sf_ok = calls_made == [200] and len(set(outs)) == 1 and outs[0] is not None
    record("T4", "row", step="8 luong dung single-flight (client)", status=dict(Counter(calls_made)), expect="1 loi goi, 8 luong nhan cung cap moi", ok=sf_ok)
    log(f"[T4] single-flight: {len(calls_made)} loi goi server, {len(set(outs))} token moi chung cho 8 luong")
    # 8. refresh gui token rac / thieu body: khong 5xx
    bad = [rf("khong-phai-token"), call("POST", base + "/auth/refresh-token", body={})]
    record("T4", "row", step="refresh token rac / thieu body", status=[b.status for b in bad], expect="401 / 400", ok=[b.status for b in bad] == [401, 400])

    allst = [s["status"] for s in steps] + [r5.status] + res + [b.status for b in bad]
    ok = True
    ok &= check("T4", "thu lai refresh(rt0) sau khi mat response -> 401 (khong cap lan 2, khong 5xx), body loi dung khung", r2.status == 401 and err_shape, f"status={r2.status}, khung loi={err_shape}")
    ok &= check("T4", "cach dung dung: 401 -> login lai thanh cong, token moi dung + xoay tiep duoc", r3.status == 200 and me.status == 200 and r4.status == 200, "login/me/refresh = 200")
    ok &= check("T4", "8 luong cung refresh 1 token: dung 1 thanh cong (xoay nguyen tu)", cs == Counter({200: 1, 401: 7}), str(dict(cs)))
    ok &= check("T4", "single-flight o client: 1 loi goi, moi luong deu co token moi", sf_ok, f"{len(calls_made)} loi goi")
    ok &= check("T4", "logout thu hoi token; moi buoc dat ky vong", all(s["ok"] for s in steps), f"{sum(s['ok'] for s in steps)}/{len(steps)} buoc")
    ok &= check("T4", "khong 5xx o bat ky buoc nao", not any(x >= 500 for x in allst if isinstance(x, int)), "")
    check("T4", "[phat hien] token mo coi (rt1 'mat') van dung duoc sau khi dang nhap lai", orphan_active,
          "ADR-023/010: chua phat hien dung lai token, token cu den khi het han van xoay duoc (gate=False)", gate=False)
    return ok


# =============================================================== T5. 429 / 503 + Retry-After
def _login(base, email):
    return call("POST", base + "/auth/login", body={"email": email, "password": PASSWORD})


def run_t5():
    c = CFG["t5"]
    stop_all()
    reset_db()
    port = CFG["app"]["port"]
    base = start_app("auth", port, ["--app.rate-limit.auth.login.ip-limit=100000", "--app.rate-limit.auth.register.ip-limit=100000",
                                    "--app.rate-limit.auth.register.principal-limit=100000",
                                    "--app.security.bcrypt.max-concurrency=1", "--app.security.bcrypt.acquire-timeout-ms=200",
                                    "--app.security.bcrypt.retry-after-seconds=1"])
    all_status, ra_missing = [], []

    def note(r):
        all_status.append(r.status)
        if r.status in (429, 503) and (retry_after(r) is None or retry_after(r) < 1):
            ra_missing.append(r.status)

    # ---- 5a. 429 theo principal (10 lan / 60 s / email): hammer vs honor Retry-After ----
    def user_pair():
        return [new_user(base) for _ in range(2)]
    uh, uo = user_pair()

    def run_429(strategy, user):
        ev, first429, rec, t0, n, ras = [], None, None, time.time(), 0, []
        while time.time() - t0 < c["max_wait_s"]:
            r = _login(base, user["email"])
            note(r)
            n += 1
            ev.append((time.time() - t0, r.status))
            if r.status == 429:
                first429 = first429 or time.time()
                ra = retry_after(r) or 1
                ras.append(ra)
                if strategy == "honor":
                    time.sleep(ra + random.uniform(0, 0.3))
            elif r.status == 200 and first429:
                rec = time.time() - first429
                break
            elif r.status not in (200,):
                break
        return {"strategy": strategy, "requests": n, "r200": sum(1 for _, s in ev if s == 200), "r429": sum(1 for _, s in ev if s == 429),
                "recovery_s": rec, "retry_after_s": max(ras) if ras else None, "series": ev}
    # moi principal da dung 1 login (new_user) -> con 9 token. Dung het roi do.
    out429 = []
    for strat, user in (("hammer", uh), ("honor", uo)):
        # dot 9 token con lai nhanh de cham tran (khong tinh vao so lieu)
        for _ in range(12):
            note(_login(base, user["email"]))
        r = run_429(strat, user)
        out429.append(r)
        record("T5", "row", part="429 principal", **{k: v for k, v in r.items() if k != "series"})
        record("T5", "series", part="429", strategy=strat, ev=r["series"])
        log(f"[T5] 429 {strat:7s}: {r['requests']} request ({r['r429']} bi 429), hoi phuc sau {r['recovery_s'] and round(r['recovery_s'], 1)}s, Retry-After={r['retry_after_s']}")

    # ---- 5b. 503 bulkhead BCrypt (max-concurrency=1): K client cung dang nhap ----
    K = c["K"]

    def run_503(strategy, users):
        res, lock = [], threading.Lock()
        t_start = time.time()
        bar = threading.Barrier(K)

        def cl(u):
            bar.wait()
            n, r503, r429, ev, t0 = 0, 0, 0, [], time.time()
            ok_at = None
            while time.time() - t0 < c["max_wait_s"]:
                r = _login(base, u["email"])
                note(r)
                n += 1
                with lock:
                    ev.append((time.time() - t_start, r.status))
                if r.status == 200:
                    ok_at = time.time() - t0
                    break
                if r.status == 503:
                    r503 += 1
                    if strategy == "honor":
                        time.sleep((retry_after(r) or 1) * random.uniform(1.0, 2.0))
                elif r.status == 429:
                    r429 += 1
                    if strategy == "honor":
                        time.sleep(retry_after(r) or 1)
                else:
                    break
            with lock:
                res.append({"n": n, "r503": r503, "r429": r429, "ok_at": ok_at, "ev": ev})
        ths = [threading.Thread(target=cl, args=(u,)) for u in users]
        [t.start() for t in ths]
        [t.join() for t in ths]
        oks = [x["ok_at"] for x in res if x["ok_at"] is not None]
        return {"strategy": strategy, "clients": K, "succeeded": len(oks), "requests": sum(x["n"] for x in res),
                "r503": sum(x["r503"] for x in res), "r429": sum(x["r429"] for x in res),
                "recovery_p50_s": pct(oks, 50), "recovery_max_s": max(oks) if oks else None,
                "series": sorted(e for x in res for e in x["ev"])}
    out503 = []
    for strat in ("hammer", "honor"):
        users = [new_user(base) for _ in range(K)]
        r = run_503(strat, users)
        out503.append(r)
        record("T5", "row", part="503 bulkhead", **{k: v for k, v in r.items() if k != "series"})
        record("T5", "series", part="503", strategy=strat, ev=r["series"])
        log(f"[T5] 503 {strat:7s}: {r['succeeded']}/{K} thanh cong, {r['requests']} request ({r['r503']} x 503, {r['r429']} x 429), "
            f"hoi phuc max {r['recovery_max_s'] and round(r['recovery_max_s'], 1)}s")
    stop_app("auth")
    h, o = out429
    bh, bo = out503
    ok = True
    ok &= check("T5", "moi 429/503 deu co Retry-After nguyen >= 1 giay", not ra_missing, f"thieu {len(ra_missing)}")
    ok &= check("T5", "khong 5xx ngoai 503 co chu dich (khong 500/502/504)", not any(s >= 500 and s != 503 for s in all_status), str(sorted(set(all_status))))
    ok &= check("T5", "429: tuan theo Retry-After thi hoi phuc sau <= 1 lan 429 them (khong dap them)", o["recovery_s"] is not None and o["r429"] <= 3,
                f"honor: {o['requests']} request, {o['r429']} x 429, hoi phuc {o['recovery_s'] and round(o['recovery_s'], 1)}s")
    ok &= check("T5", "503: moi client tuan theo Retry-After deu dang nhap duoc", bo["succeeded"] == K, f"{bo['succeeded']}/{K}, hoi phuc toi da {bo['recovery_max_s'] and round(bo['recovery_max_s'], 1)}s")
    check("T5", "[so sanh] 429: dap lien tuc gui nhieu request hon han tuan theo Retry-After", h["requests"] > 5 * o["requests"],
          f"hammer {h['requests']} vs honor {o['requests']} request; hoi phuc hammer {h['recovery_s'] and round(h['recovery_s'], 1)}s vs honor {o['recovery_s'] and round(o['recovery_s'], 1)}s (gate=False)", gate=False)
    check("T5", "[so sanh] 503: dap lien tuc ton nhieu request va co the vuong 429 cua principal", bh["requests"] > bo["requests"],
          f"hammer {bh['requests']} request ({bh['r503']} x 503, {bh['r429']} x 429, {bh['succeeded']}/{K} xong) vs honor {bo['requests']} request (gate=False)", gate=False)
    return ok


# =============================================================== T3. replica chet / rolling update sau Nginx
def _nginx_conf(ports, gw_port):
    conf = (src_dir() / "gateway" / "limits.conf").read_text()
    servers = "\n    ".join(f"server 127.0.0.1:{p} max_fails=1 fail_timeout=5s;" for p in ports)
    conf = conf.replace("include /var/run/app.inc;", servers)
    conf = conf.replace("listen 8080;", f"listen 127.0.0.1:{gw_port};")
    conf = conf.replace("resolver 127.0.0.11 valid=5s ipv6=off;", "").replace("zone app 64k;", "")
    return ("worker_processes 1;\npid /tmp/nginx.pid;\nevents { worker_connections 1024; }\nhttp {\n"
            "    access_log off;\n" + conf + "\n}\n")


def stop_nginx():
    sh(f"docker rm -f {NGINX_CONTAINER}", check=False, quiet=True)


def route(ports, first=False):
    """Ghi lai upstream cua Nginx (thay DNS Docker bang cac cong loopback) roi reload mem."""
    f = BASE / "work" / "nginx.conf"
    f.write_text(_nginx_conf(ports, CFG["t3"]["gw_port"]))
    if first:
        stop_nginx()
        sh(f"docker run -d --name {NGINX_CONTAINER} --network host -v {f}:/etc/nginx/nginx.conf:ro {CFG['t3']['nginx_image']}", quiet=True)
        for _ in range(60):
            if _alive(CFG["t3"]["gw_port"]):
                return
            time.sleep(0.25)
        raise RuntimeError("Nginx khong len: " + sh(f"docker logs {NGINX_CONTAINER}", check=False, quiet=True))
    sh(f"docker kill -s HUP {NGINX_CONTAINER}", quiet=True)


def _alive(port):
    try:
        requests.get(url_of(port) + "/health", timeout=1)
        return True
    except requests.RequestException:
        return False


def run_t3():
    c = CFG["t3"]
    stop_all()
    reset_db()
    ports = []
    nxt = [c["app_port0"]]

    def add_replica():
        p = nxt[0]
        nxt[0] += 1
        start_app(f"r{p}", p, OPEN_LIMITS, java_opts=c["java_opts"])
        return p
    for _ in range(c["replicas"]):
        ports.append(add_replica())
    route(ports, first=True)
    gw = url_of(c["gw_port"])
    log(f"[T3] {len(ports)} replica {ports} sau Nginx :{c['gw_port']}")

    owner = new_user(gw)
    tok = owner["token"]
    gid, _ = new_diagram(gw, tok, [{"id": "g"}])
    stop_ev, lock = threading.Event(), threading.Lock()
    EV = []                                       # (t_rel, role, ok, status, retries)
    T0 = time.time()
    rel = lambda: time.time() - T0
    editors, creators = [], []

    def ev(role, ok, status, retries=0):
        with lock:
            EV.append((rel(), role, ok, status, retries))

    # ---- GET lap idempotent: toi da 1 lan thu lai ----
    def reader():
        while not stop_ev.is_set():
            r = get_d(gw, gid, tok, timeout=10)
            retries = 0
            if r.ambiguous:
                time.sleep(0.15)
                retries = 1
                r = get_d(gw, gid, tok, timeout=10)
            ev("GET", r.status == 200, r.status, retries)
            time.sleep(0.02)

    # ---- PUT co version: 'safe' = khi mo ho thi doc lai roi moi quyet dinh; 'naive' = gui lai y het ----
    def editor(policy):
        did, v0 = new_diagram(gw, tok, [{"id": "seed"}])
        st = {"did": did, "v0": v0, "policy": policy, "applied": 0, "reported_fail": 0, "false_conflict": 0, "markers": [], "acked": [], "unresolved": 0}
        with lock:
            editors.append(st)
        k = 0
        while not stop_ev.is_set():
            k += 1
            marker = f"{policy}-{k}"
            g = call("GET", f"{gw}/diagrams/{did}", tok, timeout=10)
            if g.status != 200:
                ev("PUT-" + policy, False, g.status)
                time.sleep(0.1)
                k -= 1
                continue
            sent_v = g.json["version"]
            body_nodes = nodes_of(g) + [{"id": marker}]
            p = put_d(gw, tok, did, sent_v, body_nodes, timeout=10)
            retries, applied = 0, p.status == 200
            if p.ambiguous:
                if policy == "naive":
                    for _ in range(2):                                    # gui lai y het
                        retries += 1
                        time.sleep(0.2)
                        p = put_d(gw, tok, did, sent_v, body_nodes, timeout=10)
                        if not p.ambiguous:
                            break
                    applied = p.status == 200
                    if p.status == 409:
                        st["false_conflict"] += 1                          # co the server da ap dung lan dau roi
                else:
                    for _ in range(6):                                     # doc lai den khi biet chac
                        time.sleep(0.3)
                        retries += 1
                        g2 = call("GET", f"{gw}/diagrams/{did}", tok, timeout=10)
                        if g2.status != 200:
                            continue
                        if any(n["id"] == marker for n in nodes_of(g2)):
                            applied, p = True, R(200, None, {}, 0, None, 0)    # da ap dung, khong gui lai
                        elif g2.json["version"] == sent_v:
                            p = put_d(gw, tok, did, sent_v, body_nodes, timeout=10)
                            applied = p.status == 200
                            if p.ambiguous:
                                continue
                        break
                    else:
                        st["unresolved"] += 1
            if applied:
                st["acked"].append(marker)
            else:
                st["reported_fail"] += 1
            st["markers"].append(marker)
            ev("PUT-" + policy, applied, p.status, retries)
            time.sleep(0.05)

    # ---- POST /versions (khong idempotent): token trong ghi chu ----
    def creator(policy):
        did, _ = new_diagram(gw, tok, [{"id": "seed"}])
        st = {"did": did, "policy": policy, "sent": [], "client_ok": [], "client_fail": []}
        with lock:
            creators.append(st)
        k = 0
        while not stop_ev.is_set():
            k += 1
            token = f"{policy}-{k}-{uuid.uuid4().hex[:6]}"
            st["sent"].append(token)
            p = post_version(gw, tok, did, token, timeout=10)
            retries = 0
            if p.ambiguous:
                if policy == "naive":
                    for _ in range(2):
                        retries += 1
                        time.sleep(0.2)
                        p = post_version(gw, tok, did, token, timeout=10)
                        if not p.ambiguous:
                            break
                else:
                    for _ in range(6):
                        time.sleep(0.3)
                        retries += 1
                        ls = call("GET", f"{gw}/diagrams/{did}/versions?page=0&size=100", tok, timeout=10)
                        if ls.status != 200:
                            continue
                        if any(s["note"] == token for s in ls.json):
                            p = R(201, None, {}, 0, None, 0)
                            break
                        p = post_version(gw, tok, did, token, timeout=10)
                        if not p.ambiguous:
                            break
            (st["client_ok"] if p.status == 201 else st["client_fail"]).append(token)
            ev("POST-" + policy, p.status == 201, p.status, retries)
            time.sleep(0.15)

    ths = [threading.Thread(target=reader) for _ in range(c["readers"])]
    ths += [threading.Thread(target=editor, args=(pol,)) for pol in ("safe", "naive") for _ in range(c["editors_each"])]
    ths += [threading.Thread(target=creator, args=(pol,)) for pol in ("safe", "naive") for _ in range(c["creators_each"])]
    [t.start() for t in ths]

    # ---- ke hoach su co ----
    events = []                                      # (t, ten)

    def mark(name):
        events.append((rel(), name))
        log(f"[T3] t={rel():.1f}s  {name}")
    time.sleep(c["warm_s"])
    victim = ports[0]
    mark(f"kill -9 replica :{victim}")
    stop_app(f"r{victim}", kill=True)
    time.sleep(c["after_kill_s"])
    survivors = [p for p in ports if p != victim]
    new = add_replica()                                  # thay replica da chet de giu cong suat
    mark(f"them replica thay the :{new}")
    ports = survivors + [new]
    route(ports)
    time.sleep(2)
    if c["rolling"]:
        for old in survivors:                            # rolling update: them moi -> rut cu khoi upstream -> SIGTERM cu
            new = add_replica()
            mark(f"rolling: them :{new}, rut :{old}")
            ports = [p for p in ports if p != old] + [new]
            route(ports)
            time.sleep(2)
            stop_app(f"r{old}")
            time.sleep(1)
    time.sleep(c["tail_s"])
    stop_ev.set()
    [t.join() for t in ths]
    wall = rel()

    # ---- phan loai ----
    win = [(t, t + c["explain_window_s"]) for t, _ in events]
    in_win = lambda t: any(a <= t <= b for a, b in win)
    by = lambda role: [e for e in EV if e[1] == role]
    gets = by("GET")
    get_fail = [e for e in gets if not e[2]]
    get_retried = [e for e in gets if e[4] > 0]
    unexplained = [e for e in EV if (e[3] >= 500 or e[3] == 0) and not in_win(e[0])]
    sev = [e for e in EV if e[3] == 500]
    # ---- xac minh phia server ----
    tokx = call("POST", f"{gw}/auth/login", body={"email": owner["email"], "password": PASSWORD}).json["accessToken"]
    ed_rows = []
    for st in editors:
        d = get_d(gw, st["did"], tokx)
        ids = [n["id"] for n in nodes_of(d) if n["id"] != "seed"]
        dup = len(ids) - len(set(ids))
        applied_srv = len(set(ids))
        lost = [m for m in st["acked"] if m not in ids]                     # client noi OK ma server khong co
        silently_applied = [m for m in ids if m not in st["acked"]]          # client noi that bai ma server co
        ed_rows.append({"policy": st["policy"], "writes": len(st["markers"]), "applied_on_server": applied_srv, "client_ok": len(st["acked"]),
                        "applied_but_reported_failed": len(silently_applied), "acked_but_missing": len(lost), "double_apply": dup,
                        "version_delta": d.json["version"] - st["v0"], "version_ok": d.json["version"] - st["v0"] == applied_srv, "unresolved": st["unresolved"]})
    cr_rows = []
    for st in creators:
        ls = list_versions(gw, tokx, st["did"])
        cnt = Counter(s["note"] for s in ls)
        dups = sum(max(0, cnt[t] - 1) for t in st["sent"])
        applied_failed = [t for t in st["client_fail"] if cnt[t] >= 1]
        cr_rows.append({"policy": st["policy"], "sent": len(st["sent"]), "client_ok": len(st["client_ok"]), "client_fail": len(st["client_fail"]),
                        "duplicate_snapshots": dups, "applied_but_reported_failed": len(applied_failed),
                        "lost_reported_fail_not_applied": len(st["client_fail"]) - len(applied_failed)})

    def agg(rows, pol, key):
        return sum(r[key] for r in rows if r["policy"] == pol)
    tbl = {
        "GET (<=1 retry)": {"requests": len(gets), "client_failures": len(get_fail), "retried": len(get_retried), "max_retries": max([e[4] for e in gets] or [0])},
    }
    for pol in ("safe", "naive"):
        tbl[f"PUT {pol}"] = {"requests": len(by("PUT-" + pol)), "client_failures": sum(1 for e in by("PUT-" + pol) if not e[2]),
                             "retried": sum(1 for e in by("PUT-" + pol) if e[4] > 0), "max_retries": max([e[4] for e in by("PUT-" + pol)] or [0]),
                             "applied_but_reported_failed": agg(ed_rows, pol, "applied_but_reported_failed"), "double_apply": agg(ed_rows, pol, "double_apply")}
        tbl[f"POST /versions {pol}"] = {"requests": len(by("POST-" + pol)), "client_failures": sum(1 for e in by("POST-" + pol) if not e[2]),
                                        "retried": sum(1 for e in by("POST-" + pol) if e[4] > 0), "max_retries": max([e[4] for e in by("POST-" + pol)] or [0]),
                                        "applied_but_reported_failed": agg(cr_rows, pol, "applied_but_reported_failed"),
                                        "double_apply": agg(cr_rows, pol, "duplicate_snapshots")}
    for k, v in tbl.items():
        record("T3", "row", op=k, **v)
        log(f"[T3] {k:22s} {v}")
    record("T3", "series", events=events, ev=EV, wall=wall, ports=ports)
    stop_all()

    ok = True
    ok &= check("T3", "GET lap idempotent (<=1 retry): 0 loi nhin thay duoc voi client", not get_fail and tbl["GET (<=1 retry)"]["max_retries"] <= 1,
                f"{len(get_fail)} loi / {len(gets)} GET, {len(get_retried)} lan phai retry")
    ok &= check("T3", "PUT co version, cach an toan: khong ap dung 2 lan, khong mat ghi da ack, khong de mo ho",
                all(r["double_apply"] == 0 and r["version_ok"] and r["acked_but_missing"] == 0 and r["unresolved"] == 0 for r in ed_rows if r["policy"] == "safe"),
                str([r for r in ed_rows if r["policy"] == "safe"][:1]))
    ok &= check("T3", "PUT co version, thu lai mu: KHONG BAO GIO ap dung 2 lan (version guard)",
                all(r["double_apply"] == 0 and r["version_ok"] and r["acked_but_missing"] == 0 for r in ed_rows if r["policy"] == "naive"),
                f"double_apply={agg(ed_rows, 'naive', 'double_apply')}, bao that bai nhung da ap dung={agg(ed_rows, 'naive', 'applied_but_reported_failed')}")
    ok &= check("T3", "POST /versions cach an toan (token + doc lai): 0 snapshot trung", agg(cr_rows, "safe", "duplicate_snapshots") == 0,
                f"trung={agg(cr_rows, 'safe', 'duplicate_snapshots')}")
    ok &= check("T3", "khong co 5xx / loi mang khong giai thich duoc (ngoai cua so su co) va khong co 500", not unexplained and not sev,
                f"ngoai cua so={len(unexplained)}, 500={len(sev)}")
    check("T3", "[quan sat] POST /versions thu lai mu khi replica chet: trung / bao that bai nhung da ap dung", True,
          f"trung={agg(cr_rows, 'naive', 'duplicate_snapshots')}, bao that bai nhung da ap dung={agg(cr_rows, 'naive', 'applied_but_reported_failed')}, "
          f"that bai nhin thay={sum(r['client_fail'] for r in cr_rows if r['policy'] == 'naive')} (gate=False)", gate=False)
    return ok
