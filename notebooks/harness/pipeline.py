"""Quy trình đo trọn gói cho MỘT nhãn (commit) — dùng chung cho notebook và Bước 13.

  import pipeline
  pipeline.run_all('v2')                                   # build → test → hợp đồng → seed → hiệu năng → mở rộng → bảo mật
  pipeline.run_all('v2', phases=['build', 'test', 'contract', 'seed', 'perf'])   # bỏ qua bảo mật
  pipeline.run_all('v2', phases=['security'], abuse=False)                      # chỉ 46 check, không chạy 23 test lạm dụng

Các pha: build, test, contract, seed, perf (core 1/10/50/100), scal (150/200 user, readheavy, hot, mở rộng dọc), security.
Mỗi lần đo đã có kết quả thì được BỎ QUA nên chạy lại được sau khi bị ngắt. Thời gian ước tính in ra trước khi chạy.
"""
import glob
import json
import os
import pathlib
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

import runner
import versions

BASE = runner.BASE
H = BASE / "harness"
ALL_PHASES = ["build", "test", "contract", "seed", "perf", "scal", "security"]


def cfg():
    runner.reload_cfg()
    return runner.CFG


def sh(cmd, check=True, timeout=None, quiet=False, tail=3000):
    r = subprocess.run(cmd, shell=True, text=True, capture_output=True, timeout=timeout, executable="/bin/bash")
    out = (r.stdout + r.stderr).strip()
    if out and not quiet:
        print(out[-tail:])
    if check and r.returncode:
        raise RuntimeError(f"LỖI ({r.returncode}): {cmd}\n{out[-2000:]}")
    return out


def res_dir(label):
    d = BASE / "results" / label
    d.mkdir(parents=True, exist_ok=True)
    return d


def jar_exists(label):
    return (BASE / "work" / "jars" / f"{label}.jar").exists()


# ------------------------------------------------------------------ 1. lấy mã nguồn + build (R8, Q3)
def checkout(label):
    c = cfg()
    versions.ensure_repo(c.get("repo_url"))
    ref = c["versions"][label]
    wt = BASE / "work" / label
    if wt.exists():
        sh(f"git -C {versions.repo()} worktree remove --force {wt}", check=False, quiet=True)
        shutil.rmtree(wt, ignore_errors=True)
    sh(f"git -C {versions.repo()} worktree add -f --detach {wt} {ref}", quiet=True)
    info = versions.commit_info(ref)
    print(f"{label} -> {info['short']} {info['date']} {info['subject']}")
    return wt, info


def build(label):
    """Build 2 lần: lần lạnh (có tải thư viện) chỉ để mô tả; lần ấm là số Q3 dùng so sánh."""
    wt, info = checkout(label)
    sh(f"chmod +x {wt}/mvnw")
    times = []
    for _ in range(2):
        t0 = time.time()
        sh(f"cd {wt} && ./mvnw -q -B clean package -DskipTests", timeout=2400, tail=2500)
        times.append(round(time.time() - t0, 1))
    jars = [j for j in glob.glob(str(wt / "target/*.jar")) if not j.endswith(("-plain.jar", ".original"))]
    assert jars, "Không thấy jar trong target/"
    (BASE / "work" / "jars").mkdir(parents=True, exist_ok=True)
    shutil.copy(jars[0], BASE / "work" / "jars" / f"{label}.jar")
    out = {"label": label, "ref": cfg()["versions"][label], "commit": info["short"], "subject": info["subject"], "date": info["date"],
           "author": info["author"], "build_s_cold": times[0], "build_s_warm": times[1],
           "jar_mb": round(os.path.getsize(jars[0]) / 1e6, 1)}
    (res_dir(label) / "build.json").write_text(json.dumps(out, ensure_ascii=False))
    print(out)
    return out


# ------------------------------------------------------------------ 2. test (Q1, Q2 → cổng G1)
def parse_surefire(wt):
    """Đọc surefire XML. Lớp ArchUnit = file test import com.tngtech.archunit."""
    wt = pathlib.Path(wt)
    tot, suites = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}, {}
    for f in glob.glob(str(wt / "target/surefire-reports/TEST-*.xml")):
        root = ET.parse(f).getroot()
        c = {k: int(root.get(k, 0)) for k in tot}
        suites[root.get("name")] = c
        for k in tot:
            tot[k] += c[k]
    test_root = wt / "src" / "test" / "java"
    arch_fq = [str(p.relative_to(test_root).with_suffix("")).replace("/", ".")
               for p in test_root.rglob("*.java") if "com.tngtech.archunit" in p.read_text(errors="ignore")] if test_root.exists() else []
    arch_ok = bool(arch_fq) and all(fq in suites and suites[fq]["tests"] > 0 and suites[fq]["failures"] + suites[fq]["errors"] == 0 for fq in arch_fq)
    return tot, {"classes": [x.split(".")[-1] for x in arch_fq], "tests": sum(suites.get(fq, {}).get("tests", 0) for fq in arch_fq), "ok": arch_ok}


def test(label):
    wt = BASE / "work" / label
    docker = subprocess.run("docker info", shell=True, capture_output=True).returncode == 0
    shutil.rmtree(wt / "target" / "surefire-reports", ignore_errors=True)
    t0 = time.time()
    r = subprocess.run(f"cd {wt} && ./mvnw -B test", shell=True, capture_output=True, text=True, timeout=3600)
    print((r.stdout + r.stderr)[-1200:])
    tot, arch = parse_surefire(wt)
    out = {"returncode": r.returncode, **tot, "seconds": round(time.time() - t0, 1), "docker": docker, "archunit": arch,
           "skipped_note": "" if docker or not tot["skipped"] else "không có Docker: test Testcontainers bị skip"}
    (res_dir(label) / "tests.json").write_text(json.dumps(out))
    import aggregate
    ok, why = aggregate.gate_g1(label)
    print("TEST:", out)
    print("CỔNG G1:", "✓ đạt" if ok else f"✗ KHÔNG ĐẠT — {why}. Phiên bản này sẽ không được so sánh.")
    return out


# ------------------------------------------------------------------ 3. hợp đồng API (mỗi commit có thể đổi API)
CONTRACT = H / "contract.json"


def activate_contract(label):
    """Đặt contract.json của nhãn này vào harness/ (api.py đọc file đó)."""
    f = res_dir(label) / "contract.json"
    if not f.exists():
        raise FileNotFoundError(f"{label}: chưa có hợp đồng API — chạy pha 'contract' trước")
    shutil.copy(f, CONTRACT)


def contract(label):
    """Khởi động app trên DB trống, chạy contract.py, lưu kết quả riêng cho nhãn."""
    c = cfg()
    port = c["app"]["port"]
    host = f"http://localhost:{port}"
    out = BASE / "logs" / f"contract_{label}"
    out.mkdir(parents=True, exist_ok=True)
    CONTRACT.unlink(missing_ok=True)
    runner.stop_all()
    runner.reset_db(label, "empty")
    app, _ = runner.start_app(label, str(out), port)
    try:
        runner.wait_health(port, app)
        sh(f"cd {H} && python contract.py --host {host}", tail=3000)
    finally:
        runner.stop(app)
    shutil.copy(CONTRACT, res_dir(label) / "contract.json")
    base = c.get("baseline_label", "baseline")
    if label != base and (BASE / "results" / base / "contract.json").exists():
        print(contract_diff(base, label))
    return json.loads(CONTRACT.read_text())


def contract_diff(a, b):
    ja = json.loads((BASE / "results" / a / "contract.json").read_text())
    jb = json.loads((BASE / "results" / b / "contract.json").read_text())
    d = {k: (ja.get(k), jb.get(k)) for k in sorted(set(ja) | set(jb)) if ja.get(k) != jb.get(k)}
    if not d:
        return f"✓ Hợp đồng API của '{b}' giống '{a}' — so sánh công bằng."
    return (f"⚠ Hợp đồng API của '{b}' KHÁC '{a}': {d}\n   Tải đo vẫn chạy được (harness tự theo hợp đồng của từng phiên bản), "
            "nhưng nếu thay đổi làm đổi lượng việc mỗi request thì so sánh chỉ mang tính tham khảo.")


# ------------------------------------------------------------------ 4. seed
def build_seed(label, kind, per_user=0):
    c = cfg()
    out = BASE / "logs" / f"seed_{label}_{kind}"
    out.mkdir(parents=True, exist_ok=True)
    port = c["app"]["port"]
    host = f"http://localhost:{port}"
    man = res_dir(label) / f"seed_manifest_{kind}.json"
    runner.stop_all()
    runner.reset_db(label, "empty")
    app, _ = runner.start_app(label, str(out), port)
    try:
        runner.wait_health(port, app)
        mode = "small" if kind == "small" else "large"
        sh(f"cd {H} && python seed.py {mode} --host {host} --out {man} --users {c['seed']['users']} --per-user {per_user}", timeout=7200)
    finally:
        runner.stop(app)
    time.sleep(2)
    name = runner.make_template(label, kind)
    size = int(runner.psql(f"select pg_database_size('{name}')")) / 1e6
    print(f"→ template {name}: {size:.0f} MB; manifest: {man.name}")


def seed(label, force=False):
    c = cfg()
    for kind, per in (("small", 0), ("tiny", c["seed"]["tiny_per_user"]), ("large", c["seed"]["large_per_user"])):
        exists = runner.psql(f"select 1 from pg_database where datname='seed_{label}_{kind}'", check=False) == "1"
        if exists and not force:
            print(f"✓ template seed_{label}_{kind} đã có, bỏ qua")
            continue
        build_seed(label, kind, per)


# ------------------------------------------------------------------ 5. đo (P, R, S)
def bench(label, scenario, users, run, tag="", seed="small", force=False, **kw):
    d = runner.run_dir(label, scenario, users, run, tag, seed)
    if not force and (d / "meta.json").exists():
        print("✓ đã có, bỏ qua:", d.relative_to(BASE / "results"))
        return d
    return runner.bench_one(label, scenario, users, run, tag=tag, seed=seed, **kw)


def pin_profile(k, ncpu=None):
    ncpu = ncpu or os.cpu_count()
    if ncpu < k + 2:
        return None
    return {"app": ",".join(map(str, range(k))), "pg": str(ncpu - 1), "locust": str(ncpu - 2)}


def perf(label):
    """P1–P5, R1–R6: core ở 1/10/50/100 user × repeats."""
    L = cfg()["load"]
    for users in [L["unloaded_users"]] + L["levels"]:
        for r in range(1, L["repeats"] + 1):
            bench(label, "core", users, r)


def scal(label, soak=False):
    S = cfg()["scal"]
    for users in S["sweep_levels"]:
        for r in range(1, S["repeats"] + 1):
            bench(label, "core", users, r)
    for seed_ in ("tiny", "large"):
        for r in range(1, S["repeats"] + 1):
            bench(label, "readheavy", 50, r, seed=seed_)
    for users in S["hot_levels"]:
        for r in range(1, S["repeats"] + 1):
            bench(label, "hot", users, r)
    for k in S["pin_cores"]:
        prof = pin_profile(k)
        if prof is None:
            print(f"⚠ bỏ k={k}: cần ≥ {k + 2} core")
            continue
        for r in range(1, S["repeats"] + 1):
            bench(label, "core", S["pin_users"], r, tag=f"app{k}", cpus=prof)
    if soak:
        bench(label, "core", S["soak_users"], 1, tag="soak", duration=S["soak_s"])


# ------------------------------------------------------------------ 6. bảo mật (SEC, I1)
def _fresh_app(label, tag):
    c = cfg()
    port = c["app"]["port"]
    lg = BASE / "logs" / f"sec_{label}_{tag}"
    lg.mkdir(parents=True, exist_ok=True)
    runner.stop_all()
    runner.reset_db(label, "small")
    app, _ = runner.start_app(label, str(lg), port)
    runner.wait_health(port, app)
    return app, f"http://localhost:{port}"


def checks(label):
    """46 check hộp đen (SEC1, SEC2, SEC3, SEC5, SEC7, I1) + cổng G3."""
    sec = res_dir(label) / "security"
    sec.mkdir(exist_ok=True)
    app, host = _fresh_app(label, "checks")
    try:
        sh(f"cd {H} && python checks.py --host {host} --out {sec / 'checks_standalone.json'}", check=False, tail=8000)
    finally:
        runner.stop(app)
    j = json.loads((sec / "checks_standalone.json").read_text())
    g = j["summary"]["gate_G3"]
    print("CỔNG G3:", "✓ đạt" if g["ok"] else f"✗ KHÔNG ĐẠT — {g['reasons']}")
    return j


def abuse_one(label, tid):
    sec = res_dir(label) / "security"
    sec.mkdir(exist_ok=True)
    out = sec / f"abuse_{tid}.json"
    out.unlink(missing_ok=True)
    app, host = _fresh_app(label, tid)       # app + DB mới: bộ đếm rate limit về 0
    try:
        sh(f"cd {H} && python abuse.py --host {host} --only {tid} --out {out}", check=False, quiet=True)
    finally:
        runner.stop(app)
    if not out.exists():
        print(f"⚠ {tid}: không có kết quả")
        return None
    return json.loads(out.read_text())["results"][0]


def security(label, abuse=True, post_load=True):
    checks(label)
    if post_load:
        bench(label, "core", 50, 1, tag="sec", duration=60, warmup=20, security_after=True)
    if abuse:
        import abuse as ab
        for tid in ab.CASES:
            r = abuse_one(label, tid)
            if r:
                print(f"  {r['status']:<5} {tid} {r['title']}")


# ------------------------------------------------------------------ 7. máy đo
def calibrate_locust(label, write=True):
    """Chạy core @100 với 1/2/3 process Locust; nếu RPS tăng > 10% thì ghi số process tốt nhất vào config.json.
    (Máy 4 core mà Locust 1 process bão hòa → mọi mức ≥ 50 user bị đánh dấu không hợp lệ.)"""
    import aggregate
    for p in (1, 2, 3):
        bench(label, "core", 100, 1, tag=f"val-p{p}", duration=60, warmup=20, processes=p)
    runs = aggregate.load_runs()
    v = runs[(runs.label == label) & runs.tag.str.startswith("val-p")].sort_values("tag")
    ok = v[v.g2_ok]
    base = float(v[v.tag == "val-p1"].rps.iloc[0])
    pool = ok if len(ok) else v
    best = pool.sort_values("rps").iloc[-1]
    n = int(best.tag.split("-p")[1])
    gain = best.rps / base - 1
    print(v[["tag", "rps", "p95", "lc_cpu_mean", "app_cpu_mean", "sys_cpu_mean", "client_bound"]].round(1).to_string())
    if gain > 0.10 and write:
        path = BASE / "config.json"
        c = json.loads(path.read_text())
        c["load"]["locust_processes"] = n
        path.write_text(json.dumps(c, indent=1))
        print(f"⚠ Locust 1 process là nút thắt (+{gain * 100:.0f}% khi dùng {n}). Đã ghi locust_processes = {n} vào config.json. "
              "ĐO LẠI các mức tải đã có (xóa results/<nhãn>/core* hoặc dùng force=True) vì số cũ không hợp lệ.")
    else:
        print("✓ 1 process Locust đủ." if gain <= 0.10 else f"⚠ nên đặt locust_processes = {n}")
    return n


# ------------------------------------------------------------------ gộp
def estimate(phases, abuse=True):
    c = cfg()
    L, S = c["load"], c["scal"]
    per = (L["warmup_s"] + L["duration_s"] + 40) / 60
    mins = {"build": 6, "test": 5, "contract": 1, "seed": 12,
            "perf": per * (1 + len(L["levels"])) * L["repeats"],
            "scal": per * S["repeats"] * (len(S["sweep_levels"]) + 2 + len(S["hot_levels"]) + len(S["pin_cores"])),
            "security": 3 + per + (23 * 0.6 if abuse else 0)}
    return sum(mins[p] for p in phases), mins


def run_all(label, phases=None, abuse=True, ref=None, force_build=False):
    """Đo trọn gói một nhãn. ref: nếu truyền thì đăng ký luôn nhãn = commit đó (phải nằm trên main)."""
    if ref:
        versions.add_version(label, ref, cfg=None)
    c = cfg()
    if label not in c.get("versions", {}):
        raise KeyError(f"Nhãn '{label}' chưa đăng ký: versions.add_version('{label}', '<commit>')")
    phases = list(phases or ALL_PHASES)
    total, mins = estimate(phases, abuse)
    print(f"=== {label} ({c['versions'][label]}) — pha: {', '.join(phases)} — ước tính ~{total:.0f} phút ({total / 60:.1f} giờ)")
    t0 = time.time()
    if "build" in phases and (force_build or not jar_exists(label)):
        build(label)
    elif "build" in phases:
        print("✓ jar đã có, bỏ qua build (force_build=True để build lại)")
    if "test" in phases:
        test(label)
    if "contract" in phases:
        contract(label)
    activate_contract(label)       # luôn dùng hợp đồng của đúng phiên bản đang đo
    if "seed" in phases:
        seed(label)
    if "perf" in phases:
        perf(label)
    if "scal" in phases:
        scal(label)
    if "security" in phases:
        security(label, abuse=abuse)
    print(f"=== {label} xong sau {(time.time() - t0) / 60:.0f} phút. Chạy report.show(base='baseline', labels=['baseline', '{label}'])")
    return label
