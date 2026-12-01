"""Dieu phoi MOT lan do: reset DB -> khoi dong app -> warm-up -> do -> thu thap -> dung app.

  import runner; runner.bench_one('baseline', 'core', 50, 1)
Ket qua: results/<label>/<scenario>[-seed][-tag]/u<users>/run<k>/
  meta.json, locust_stats.csv, locust_stats_history.csv, locust_failures.csv, res.csv (CPU/RSS moi 1 s),
  gc_<port>.log (R6), sql.json (R2), app_<port>.log, [checks_post.json (SEC6)]
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

import psutil
import requests

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/bench"))
H = BASE / "harness"
SCEN_CLASS = {"core": "CoreUser", "readheavy": "ReadUser", "hot": "HotUser"}
CFG, PG = {}, {}


def reload_cfg():
    global CFG, PG
    CFG = json.loads((BASE / "config.json").read_text())
    PG = CFG.get("pg", {})


if (BASE / "config.json").exists():
    reload_cfg()


def scen_class(scenario):
    return "CaseUser" if scenario.startswith("case_") else SCEN_CLASS[scenario]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ postgres
def psql(sql, db=None, check=True):
    cmd = ["psql", "-h", PG["host"], "-p", str(PG["port"]), "-U", PG["user"], "-d", db or "postgres",
           "-v", "ON_ERROR_STOP=1", "-qAtc", sql]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"psql failed: {sql}\n{r.stderr}")
    return r.stdout.strip()


def reset_db(label, kind="small"):
    """kind: 'empty' | 'small' | 'tiny' | 'large' (tao lai DB tu template seed_<label>_<kind>)."""
    db = PG["db"]
    psql(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
    psql(f'CREATE DATABASE "{db}"' if kind == "empty" else f'CREATE DATABASE "{db}" TEMPLATE "seed_{label}_{kind}"')


def make_template(label, kind):
    """Chup DB hien tai (app phai dang dung) thanh template seed_<label>_<kind>."""
    name = f"seed_{label}_{kind}"
    psql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    psql(f'CREATE DATABASE "{name}" TEMPLATE "{PG["db"]}"')
    return name


def pin_pg(cpus=None):
    """Ghim postgres vao danh sach core; cpus=None => TRA VE tat ca core.
    (Ban cu khong bao gio go ghim => moi lan do sau S4 deu chay postgres tren 1 core.)"""
    lst = [int(x) for x in str(cpus).split(",")] if cpus else list(range(psutil.cpu_count()))
    for p in psutil.process_iter(["name"]):
        if p.info["name"] in ("postgres", "postmaster"):
            try:
                p.cpu_affinity(lst)
            except psutil.Error:
                pass


# ------------------------------------------------------------------ app
def app_env(port):
    env = dict(os.environ)
    env.update({k: str(v) for k, v in CFG["app"]["env"].items()})
    env["SERVER_PORT"] = str(port)
    return env


def jar_of(label):
    return str(BASE / "work" / "jars" / f"{label}.jar")


def start_app(label, out, port, cpus=None):
    opts = list(CFG["app"]["java_opts"]) + [f"-Xlog:gc:file={out}/gc_{port}.log:uptime"]
    cmd = ["java", *opts, "-jar", jar_of(label)]
    if cpus:
        cmd = ["taskset", "-c", str(cpus)] + cmd
    logf = open(f"{out}/app_{port}.log", "w")
    p = subprocess.Popen(cmd, env=app_env(port), stdout=logf, stderr=subprocess.STDOUT, cwd=str(BASE / "work" / label))
    return p, time.time()


def wait_health(port, proc=None, timeout=240):
    url = f"http://localhost:{port}{CFG['app']['health_path']}"
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"app thoat som (code {proc.returncode}); xem app_{port}.log")
        try:
            if requests.get(url, timeout=2).status_code == 200:
                return time.time() - t0
        except requests.RequestException:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"app khong len sau {timeout}s: {url}")


def stop(p, timeout=40):
    if p is None or p.poll() is not None:
        return
    p.terminate()
    try:
        p.wait(timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


def stop_all():
    subprocess.run(["pkill", "-f", "work/jars/"], capture_output=True)
    subprocess.run(["pkill", "-f", "nginx: master"], capture_output=True)
    time.sleep(1.5)


def start_nginx(out, ports):
    ups = " ".join(f"server 127.0.0.1:{p};" for p in ports)
    conf = f"""worker_processes 2;
pid {out}/nginx.pid;
error_log {out}/nginx_err.log;
events {{ worker_connections 8192; }}
http {{
  access_log off;
  upstream app {{ {ups} keepalive 128; }}
  server {{ listen {CFG['app']['port']};
    location / {{ proxy_pass http://app; proxy_http_version 1.1; proxy_set_header Connection ""; proxy_set_header Host $host; }} }}
}}
"""
    (pathlib.Path(out) / "nginx.conf").write_text(conf)
    return subprocess.Popen(["nginx", "-c", f"{out}/nginx.conf", "-g", "daemon off;"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ------------------------------------------------------------------ sampler (R1, R4, R7)
class Sampler(threading.Thread):
    """CPU%/RSS moi giay cho: app(java), pg(postgres), lc(locust + con), ng(nginx)."""

    def __init__(self, out_csv, app_procs, get_locust, get_nginx, interval=1.0):
        super().__init__(daemon=True)
        self.out_csv, self.app_procs, self.get_locust, self.get_nginx = out_csv, app_procs, get_locust, get_nginx
        self.interval, self.stop_ev, self.cache = interval, threading.Event(), {}

    @staticmethod
    def _tree(p):
        if p is None or p.poll() is not None:
            return []
        try:
            return [p.pid] + [c.pid for c in psutil.Process(p.pid).children(recursive=True)]
        except psutil.Error:
            return [p.pid]

    def _pids(self):
        return {"app": [p.pid for p in self.app_procs if p.poll() is None],
                "pg": [p.pid for p in psutil.process_iter(["name"]) if p.info["name"] == "postgres"],
                "lc": self._tree(self.get_locust()), "ng": self._tree(self.get_nginx())}

    def _read(self, pids):
        cpu = rss = 0.0
        for pid in pids:
            p = self.cache.get(pid)
            try:
                if p is None:
                    p = self.cache[pid] = psutil.Process(pid)   # lan doc dau cua process moi = 0 (psutil)
                cpu += p.cpu_percent(None)
                rss += p.memory_info().rss
            except psutil.Error:
                self.cache.pop(pid, None)
        return cpu, rss / 1048576

    def run(self):
        with open(self.out_csv, "w") as f:
            f.write("t,sys_cpu,app_cpu,app_rss_mb,pg_cpu,pg_rss_mb,lc_cpu,lc_rss_mb,ng_cpu\n")
            psutil.cpu_percent(None)
            while not self.stop_ev.wait(self.interval):
                g = self._pids()
                a, b, c, d = (self._read(g[k]) for k in ("app", "pg", "lc", "ng"))
                f.write(f"{time.time():.2f},{psutil.cpu_percent(None):.1f},{a[0]:.1f},{a[1]:.1f},"
                        f"{b[0]:.1f},{b[1]:.1f},{c[0]:.1f},{c[1]:.1f},{d[0]:.1f}\n")
                f.flush()


# ------------------------------------------------------------------ locust
def run_locust(prefix, out, scenario, users, duration, spawn_rate, env, processes=1, pin=None, reset=True, stop_timeout=None):
    cmd = ["locust", "-f", str(H / "locustfile.py"), scen_class(scenario), "--headless",
           "--host", env["BENCH_HOST"], "-u", str(users), "-r", str(spawn_rate), "-t", f"{int(duration)}s",
           "--csv", str(prefix), "--csv-full-history", "--only-summary"]
    if reset:
        cmd.append("--reset-stats")
    if stop_timeout:
        cmd += ["--stop-timeout", str(stop_timeout)]
    if processes > 1:
        cmd += ["--processes", str(processes)]
    if pin:
        cmd = ["taskset", "-c", str(pin)] + cmd
    logf = open(f"{out}/locust_{pathlib.Path(prefix).name}.log", "w")
    return subprocess.Popen(cmd, env=env, stdout=logf, stderr=subprocess.STDOUT, cwd=str(H))


# ------------------------------------------------------------------ collectors
def collect_sql(out):
    """R2: tong so cau SQL (ke ca BEGIN/COMMIT) va so cau KHONG tinh lenh tien ich."""
    db = PG["db"]
    where = (f"dbid=(select oid from pg_database where datname='{db}') and query not ilike '%pg_stat_statements%'")
    util = "upper(ltrim(query)) ~ '^(BEGIN|COMMIT|ROLLBACK|SET|SHOW|SAVEPOINT|RELEASE|DISCARD|DEALLOCATE)'"
    try:
        calls = psql(f"select coalesce(sum(calls),0) from pg_stat_statements where {where}", db)
        stmt = psql(f"select coalesce(sum(calls),0) from pg_stat_statements where {where} and not ({util})", db)
        top = psql("select coalesce(json_agg(t),'[]'::json) from (select calls, round(total_exec_time::numeric,1) as total_ms, "
                   f"rows, left(query,160) as q from pg_stat_statements where {where} order by total_exec_time desc limit 12) t", db)
        d = {"calls": float(calls or 0), "statements": float(stmt or 0), "top": json.loads(top or "[]")}
    except Exception as e:
        d = {"error": str(e)[:200]}
    (pathlib.Path(out) / "sql.json").write_text(json.dumps(d, indent=1))
    return d


def db_size():
    try:
        return int(psql(f"select pg_database_size('{PG['db']}')"))
    except Exception:
        return None


def pg_settings():
    try:
        rows = psql("select name||'='||setting from pg_settings where name in ('shared_buffers','max_connections',"
                    "'synchronous_commit','fsync','work_mem','wal_level','effective_cache_size','server_version')")
        return dict(r.split("=", 1) for r in rows.splitlines() if "=" in r)
    except Exception:
        return {}


def sh_out(cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    return (r.stdout + r.stderr).strip()


def hot_version(host, hot):
    import api
    r = requests.get(f"{host}/api/v1/diagrams/{hot['id']}", headers={"X-Share-Token": hot["edit_token"]}, timeout=30)
    r.raise_for_status()
    return r.json()[api.C["version_field"]]


# ------------------------------------------------------------------ main entry
def run_dir(label, scenario, users, run, tag="", seed="small"):
    name = scenario + (f"-{seed}" if seed != "small" else "") + (f"-{tag}" if tag else "")
    return BASE / "results" / label / name / f"u{users}" / f"run{run}"


def bench_one(label, scenario, users, run, seed="small", duration=None, warmup=None, tag="", cpus=None,
              instances=1, security_after=False, processes=None, spawn_rate=None, proxy=False):
    """Mot lan do. cpus = {'app': '0,1', 'pg': '2', 'locust': '3'} hoac None (khong ghim)."""
    reload_cfg()
    L = CFG["load"]
    duration = duration or L["duration_s"]
    warmup = L["warmup_s"] if warmup is None else warmup
    processes = processes or L["locust_processes"]
    spawn_rate = spawn_rate or L["spawn_rate"]
    cpus = cpus or {}
    out = run_dir(label, scenario, users, run, tag, seed)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    log(f"=== {label} | {out.parent.parent.name} | users={users} | run={run} | seed={seed} | inst={instances} | cpus={cpus or 'free'}")

    stop_all()
    reset_db(label, seed)
    pin_pg(cpus.get("pg"))           # None => go ghim tu lan do truoc
    port0 = CFG["app"]["port"]
    use_proxy = proxy or instances > 1
    ports = [9101 + i for i in range(instances)] if use_proxy else [port0]
    app_cpu_list = None
    if cpus.get("app"):
        all_c = str(cpus["app"]).split(",")
        per = max(len(all_c) // instances, 1)
        app_cpu_list = [",".join(all_c[i * per:(i + 1) * per]) or all_c[-1] for i in range(instances)]

    procs, startup, nginx, holder = [], 0.0, None, {"lc": None}
    t_app = time.time()
    try:
        for i, port in enumerate(ports):
            p, _ = start_app(label, str(out), port, app_cpu_list[i] if app_cpu_list else None)
            procs.append(p)
            startup = max(startup, wait_health(port, p))
        if use_proxy:
            nginx = start_nginx(str(out), ports)
            wait_health(port0)
        psql("CREATE EXTENSION IF NOT EXISTS pg_stat_statements", PG["db"], check=False)
        pin_pg(cpus.get("pg"))
        log(f"app len sau {startup:.1f}s")

        host = f"http://localhost:{port0}"
        env = dict(os.environ, BENCH_BASE=str(BASE), BENCH_HOST=host, BENCH_SCENARIO=scenario,
                   BENCH_WAIT_MIN=str(L["wait"][0]), BENCH_WAIT_MAX=str(L["wait"][1]), BENCH_PG_RESET="1",
                   BENCH_PG_DB=PG["db"], BENCH_PG_HOST=PG["host"], BENCH_PG_USER=PG["user"],
                   BENCH_SEEDED_USERS=str(CFG["seed"]["users"]))
        manifest, hot_before, hot = None, None, None
        if scenario == "readheavy":
            manifest = BASE / "results" / label / f"seed_manifest_{seed}.json"
            if not manifest.exists():
                raise FileNotFoundError(f"thieu {manifest}: chay buoc Seed voi '{seed}' truoc")
        if scenario.startswith("case_"):
            env["BENCH_CASE"] = scenario[5:]
            mf = BASE / "results" / label / f"seed_manifest_{seed}.json"
            manifest = mf if mf.exists() else None
        if scenario == "hot":
            manifest = out / "manifest_hot.json"
            subprocess.run([sys.executable, str(H / "seed.py"), "hot", "--host", host, "--out", str(manifest)],
                           check=True, cwd=str(H), env=env)
            hot = json.loads(manifest.read_text())["hot"]
            hot_before = hot_version(host, hot)
        env["BENCH_MANIFEST"] = str(manifest or "")

        sampler = Sampler(str(out / "res.csv"), procs, lambda: holder["lc"], lambda: nginx)
        sampler.start()
        if warmup and scenario != "hot":
            w = run_locust(out / "warmup", out, scenario, min(20, users), warmup, 20, dict(env, BENCH_PG_RESET="0"),
                           1, cpus.get("locust"), reset=False)
            holder["lc"] = w
            w.wait()
            holder["lc"] = None
            log("warm-up xong")

        size0 = db_size()
        t_start = time.time()
        # hot: khong reset-stats (version truoc/sau tinh tren ca lan chay) va --stop-timeout de request dang bay
        # hoan tat => PUT da commit luon duoc dem (neu khong, cong thuc mat cap nhat bao dong gia).
        lc = run_locust(out / "locust", out, scenario, users, duration, spawn_rate, env, processes, cpus.get("locust"),
                        reset=(scenario != "hot"), stop_timeout=(30 if scenario == "hot" else None))
        holder["lc"] = lc
        lc.wait()
        t_end = time.time()
        holder["lc"] = None
        size1 = db_size()
        log(f"locust xong (exit {lc.returncode}) sau {t_end - t_start:.0f}s")

        collect_sql(out)
        hot_info = {"before": hot_before, "after": hot_version(host, hot)} if hot else None
        if security_after:   # SEC6: chay lai nhom bat buoc ngay sau khi chiu tai, tren cung app
            subprocess.run([sys.executable, str(H / "checks.py"), "--host", host, "--crit-only",
                            "--out", str(out / "checks_post.json")], cwd=str(H), env=env,
                           stdout=open(out / "checks_post.log", "w"), stderr=subprocess.STDOUT)
        sampler.stop_ev.set()
        sampler.join(5)
    finally:
        for p in procs:
            stop(p)
        stop(nginx)
        pin_pg(None)

    meta = {
        "label": label, "scenario": scenario, "tag": tag, "users": users, "run": run, "seed": seed,
        "duration": duration, "warmup": warmup, "spawn_rate": spawn_rate, "processes": processes,
        "instances": instances, "proxy": use_proxy, "cpus": cpus, "startup_s": round(startup, 2),
        "t_app_start": t_app, "t_locust_start": t_start, "t_locust_end": t_end,
        "t_measure_start": t_start + (0 if scenario == "hot" else users / spawn_rate + 1.0),
        "db_bytes_before": size0, "db_bytes_after": size1, "hot": hot_info,
        "commit": sh_out(["git", "rev-parse", "--short", "HEAD"], cwd=str(BASE / "work" / label)),
        "java_opts": CFG["app"]["java_opts"], "java": (sh_out(["java", "-version"]).splitlines() or [""])[0],
        "pg_settings": pg_settings(), "locust_exit": lc.returncode,
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    return out
