"""Tu kiem tra harness KHONG can app: du lieu gia lap (Locust CSV, res.csv, GC log, sql.json, ket qua check)
-> kiem tra cong thuc thuoc do va cong hop le cho ra dung so da biet truoc.

  python selftest.py        (in "SELFTEST OK" hoac AssertionError chi ro cho sai)
"""
import base64
import hashlib
import hmac
import json
import math
import os
import pathlib
import random
import sys
import tempfile

TMP = pathlib.Path(tempfile.mkdtemp(prefix="bench_selftest_"))
os.environ["BENCH_BASE"] = str(TMP)
sys.path.insert(0, str(pathlib.Path(__file__).parent))

import api            # noqa: E402
import aggregate as ag  # noqa: E402
import checks as ck   # noqa: E402  (chi dung summarize)

PCT = ["50%", "66%", "75%", "80%", "90%", "95%", "98%", "99%", "99.9%", "99.99%", "100%"]
T0 = 1_700_000_000.0
passed = []


def ok(name):
    passed.append(name)
    print("  ✓", name)


def stats_row(typ, name, n, f, p50, p95, p99, rps, size=500):
    row = {"Type": typ, "Name": name, "Request Count": n, "Failure Count": f, "Median Response Time": p50,
           "Average Response Time": p50, "Min Response Time": 1, "Max Response Time": p99 * 2, "Average Content Size": size,
           "Requests/s": rps, "Failures/s": 0}
    row.update({k: p50 for k in PCT})
    row.update({"95%": p95, "99%": p99})
    return row


def write_csv(path, rows):
    import pandas as pd
    pd.DataFrame(rows).to_csv(path, index=False)


def make_run(label, scenario, users, run=1, *, rps=100.0, fail=0, p50=10, p95=40, p99=80, tag="", seed="small",
             app_cpu=150.0, pg_cpu=50.0, lc_cpu=30.0, exit_code=0, hot=None, hot_events=None, duration=60):
    d = ag.RES / label / (scenario + (f"-{seed}" if seed != "small" else "") + (f"-{tag}" if tag else "")) / f"u{users}" / f"run{run}"
    d.mkdir(parents=True, exist_ok=True)
    spawn = 20
    t_start, t_end = T0, T0 + duration
    t_meas = t_start + users / spawn + 1.0
    n = int(rps * duration)
    rows = [stats_row("POST", "/api/v1/diagrams", n, fail, p50, p95, p99, rps)]
    if hot_events:
        rows += [stats_row("HOT", k, v, 0, 0, 0, 0, 0) for k, v in hot_events.items()]
    rows.append(stats_row("", "Aggregated", n, fail, p50, p95, p99, rps))
    write_csv(d / "locust_stats.csv", rows)
    # history: ramp-up (dem tang 10/s) -> --reset-stats luc het spawn (dem ve 0) -> tang deu rps/s
    reset_at = int(t_start + users / spawn)
    hist = [{"Timestamp": t, "Type": "", "Name": "Aggregated", "Total Request Count": 10 * (t - int(t_start) + 1)}
            for t in range(int(t_start), reset_at)]
    for t in range(reset_at, int(t_end) + 1):
        hist.append({"Timestamp": t, "Type": "", "Name": "Aggregated", "Total Request Count": int(rps * (t - reset_at))})
    write_csv(d / "locust_stats_history.csv", hist)
    res = [{"t": T0 + k, "sys_cpu": 50, "app_cpu": app_cpu, "app_rss_mb": 500 + k * 0.01, "pg_cpu": pg_cpu, "pg_rss_mb": 100,
            "lc_cpu": lc_cpu, "lc_rss_mb": 50, "ng_cpu": 0} for k in range(int(duration) + 1)]
    write_csv(d / "res.csv", res)
    # GC: app khoi dong o T0-10 => uptime = t - (T0-10). 1 pause truoc cua so (bo), 2 pause trong cua so.
    up = lambda t: t - (T0 - 10)
    (d / "gc_8080.log").write_text(
        f"[{up(T0) :.3f}s] GC(0) Pause Young (Normal) (G1 Evacuation Pause) 50M->10M(256M) 100.000ms\n"
        f"[{up(t_meas + 5):.3f}s] GC(1) Pause Young (Normal) (G1 Evacuation Pause) 50M->10M(256M) 3.500ms\n"
        f"[{up(t_meas + 6):.3f}s] GC(2) Concurrent Mark Cycle 50.000ms\n"
        f"[{up(t_meas + 9):.3f}s] GC(3) Pause Remark 60M->60M(256M) 1.500ms\n")
    (d / "sql.json").write_text(json.dumps({"calls": 5.0 * n, "statements": 3.0 * n, "top": []}))
    meta = {"label": label, "scenario": scenario, "tag": tag, "users": users, "run": run, "seed": seed, "duration": duration,
            "warmup": 0, "spawn_rate": spawn, "processes": 1, "instances": 1, "proxy": False, "cpus": {}, "startup_s": 7.0,
            "t_app_start": T0 - 10, "t_locust_start": t_start, "t_locust_end": t_end,
            "t_measure_start": t_start if scenario == "hot" else t_meas,
            "db_bytes_before": 1_000_000, "db_bytes_after": 1_000_000 + 1024 * n, "hot": hot, "commit": "abc", "locust_exit": exit_code}
    (d / "meta.json").write_text(json.dumps(meta))
    return d


def jwt(payload, key=b"k" * 32):
    h = api.b64e(json.dumps({"alg": "HS256"}).encode())
    p = api.b64e(json.dumps(payload).encode())
    s = api.b64e(hmac.new(key, f"{h}.{p}".encode(), hashlib.sha256).digest())
    return f"{h}.{p}.{s}"


# ------------------------------------------------------------------ 1. JWT tamper thuc su doi chu ky (AUTHN-03)
def t_tamper():
    rnd = random.Random(1)
    for i in range(2000):
        t = jwt({"sub": str(i), "n": rnd.random()})
        bad = api.tamper_signature(t)
        assert bad != t
        assert api.b64d(bad.split(".")[2]) != api.b64d(t.split(".")[2]), "tamper khong doi byte chu ky"
    # minh hoa loi cu: doi ky tu CUOI 'A'->'B' khong doi byte (bit dem)
    s = api.b64e(bytes(31) + b"\x00")
    assert s.endswith("A") and api.b64d(s[:-1] + "B") == api.b64d(s)
    ok("AUTHN-03: sua chu ky luon doi byte (cach cu doi ky tu cuoi co the khong doi gi)")


# ------------------------------------------------------------------ 2. mark() cho Locust
class FakeResp:
    def __init__(self, code, body):
        self.status_code, self._b, self.text, self.result = code, body, json.dumps(body), None

    def json(self):
        return self._b

    def failure(self, msg):
        self.result = ("fail", msg)

    def success(self):
        self.result = ("ok", None)


def t_mark():
    r = FakeResp(200, {"id": 1})
    assert api.mark(r, (200,), ("id", "version")) is None and r.result[0] == "fail"
    r = FakeResp(500, {})
    assert api.mark(r, (200,)) is None and "500" in r.result[1]
    r = FakeResp(200, [1, 2])
    assert api.mark(r, (200,), ("_list",)) is not None and r.result[0] == "ok"
    r = FakeResp(409, {})
    assert api.mark(r, (200, 409)) is not None
    ok("P5: sai status / thieu truong JSON => failure")


def t_update_body():
    b = api.update_body("t", {"nodes": [], "edges": []}, 3)
    assert b["diagramType"] == "UML" and b["isPublic"] is False and b["version"] == 3
    assert api.update_body("t", {}, 1, "ERD", True)["isPublic"] is True
    ok("PUT luon gui diagramType + isPublic (server bat buoc / tu dat false)")


# ------------------------------------------------------------------ 3. run_metrics: R1, R2, R5, R6, window
def t_run_metrics():
    d = make_run("unit", "core", 50, rps=100, duration=60, app_cpu=150, pg_cpu=50)
    m = ag.run_metrics(d)
    # reset luc T0+2.5 -> lam tron T0+2 (int), cua so do bat dau T0+3.5 => history t0e = T0+3 (lan cuoi <= t0)
    w = ag.window_requests(d / "locust_stats_history.csv", T0 + 3.5, T0 + 60)
    assert w is not None and w[0] == 100 * (60 - 3), w
    # CPU (150+50)% = 2 core-giay/giay; cua so [T0+3, T0+60] => moi giay 2 core-s, request 100/s => 20 ms CPU/request
    assert abs(m["cpu_ms_per_req"] - 20.0) < 0.5, m["cpu_ms_per_req"]
    assert m["sql_per_req"] == 5.0 and m["sql_stmt_per_req"] == 3.0
    assert abs(m["db_growth_kb_per_req"] - 1.0) < 1e-9
    assert m["gc_pause_ms"] == 5.0 and m["gc_count"] == 2, (m["gc_pause_ms"], m["gc_count"])  # 100 ms truoc cua so bi loai
    assert m["g2_ok"] and m["g2_why"] == ""
    ok("R1 CPU-ms/req = 20 ms (cua so canh theo history), R2 = 5 / 3 cau, R5 = 1 KB/req, R6 = 5 ms (chi trong cua so)")


def t_gate_g2():
    m = ag.run_metrics(make_run("unit", "core", 100, rps=100, fail=6, exit_code=1))
    assert not m["g2_ok"] and "loi" in m["g2_why"] and "locust exit 1" in m["g2_why"]
    m = ag.run_metrics(make_run("unit", "core", 10, rps=100, lc_cpu=95))
    assert not m["g2_ok"] and "bao hoa" in m["g2_why"]
    ok("G2: co loi / Locust exit != 0 / Locust bao hoa CPU => lan do khong hop le")


# ------------------------------------------------------------------ 4. S3 mat cap nhat
def t_lost_updates():
    m = ag.run_metrics(make_run("unit", "hot", 10, hot={"before": 2, "after": 102}, hot_events={"put_ok": 100, "put_conflict": 50}))
    assert m["lost_updates"] == 0 and abs(m["conflict_rate"] - 100 / 3) < 1e-9
    # server tang version nguyen tu va nhan PUT cu: version van = before + ok, chi bat duoc qua put_stale_accepted
    m = ag.run_metrics(make_run("unit", "hot", 50, hot={"before": 2, "after": 102},
                                hot_events={"put_ok": 100, "put_conflict": 0, "put_stale_accepted": 7}))
    assert m["lost_updates_formula"] == 0 and m["lost_updates"] == 7
    # ghi de mat: version tang it hon so PUT 200
    m = ag.run_metrics(make_run("unit", "hot", 50, run=2, hot={"before": 2, "after": 97}, hot_events={"put_ok": 100}))
    assert m["lost_updates_formula"] == -5 and m["lost_updates"] == 5
    # server commit nhieu hon client dem (request dang bay luc dung): KHONG phai mat cap nhat
    m = ag.run_metrics(make_run("unit", "hot", 10, run=3, hot={"before": 2, "after": 117}, hot_events={"put_ok": 100}))
    assert m["lost_updates"] == 0 and m["uncounted_commits"] == 15
    ok("S3: mat = max(-gap,0) + PUT cu duoc chap nhan; gap > 0 chi la dem thieu (khong bao dong gia)")


# ------------------------------------------------------------------ 5. aggregate + scorecard + compare
def t_scorecard():
    for lbl, rps_by_u in (("baseline", {1: 20, 10: 150, 50: 300, 100: 310}), ("v2", {1: 25, 10: 180, 50: 400, 100: 500})):
        for u, r in rps_by_u.items():
            for run in (1, 2):
                fail = 3 if (lbl == "v2" and u == 100 and run == 2) else 0   # v2@100: 1 lan lap co loi => ca cau hinh ✗ G2
                make_run(lbl, "core", u, run, rps=r + run, fail=fail, p95=10 + u, exit_code=1 if fail else 0)
        (ag.RES / lbl / "tests.json").write_text(json.dumps(
            {"returncode": 0, "tests": 40, "failures": 0, "errors": 0, "skipped": 3,
             "archunit": {"classes": ["ArchitectureTest"], "tests": 3, "ok": True}}))
        (ag.RES / lbl / "build.json").write_text(json.dumps({"jar_mb": 60.0, "build_s_cold": 120, "build_s_warm": 30}))
    runs = ag.load_runs()
    runs = runs[runs.label.isin(["baseline", "v2"])]
    a = ag.aggregate(runs)
    show, num = ag.scorecard(a, checks=ag.pd.DataFrame(), labels=["baseline", "v2"], abuse=ag.pd.DataFrame())
    row = lambda name: show[show.thuoc_do == name].iloc[0]
    assert row("p95 @100 user")["v2"].startswith("✗ G2"), row("p95 @100 user")["v2"]
    assert row("p95 @100 user")["baseline"] == "110.00"
    p1 = row("Throughput dinh (muc tai hop le cao nhat)")
    assert p1["v2"].endswith("@50u") and p1["baseline"].endswith("@100u"), (p1["v2"], p1["baseline"])
    assert row("Cong build/test")["v2"] == "✓ dat"
    cmp_ = ag.compare(a)
    v100 = cmp_[(cmp_.users == 100) & (cmp_.metric == "rps")].iloc[0]
    assert v100.verdict.startswith("khong so sanh") and "G2 v2" in v100.verdict
    v50 = cmp_[(cmp_.users == 50) & (cmp_.metric == "rps")].iloc[0]
    assert v50.verdict == "tot hon" and abs(v50["delta_%"] - (401.5 - 301.5) / 301.5 * 100) < 1e-6
    ok("Scorecard: o khong dat G2 hien '✗ G2 (ly do)'; P1 chi lay muc tai hop le; compare bo qua cau hinh ✗ G2")


def t_gate_g1():
    lbl = "g1"
    (ag.RES / lbl).mkdir(parents=True, exist_ok=True)
    (ag.RES / lbl / "tests.json").write_text(json.dumps({"returncode": 1, "tests": 0, "failures": 0, "errors": 0}))
    good, why = ag.gate_g1(lbl)
    assert not good and "0 test" in why and "exit 1" in why
    (ag.RES / lbl / "tests.json").write_text(json.dumps({"returncode": 0, "tests": 5, "failures": 1, "errors": 0}))
    assert not ag.gate_g1(lbl)[0]
    ok("G1: compile loi (0 test, exit != 0) hoac test do => khong dat (ban cu bao xanh)")


# ------------------------------------------------------------------ 6. G3 + nhom bao mat
def t_gate_g3():
    def res(cid, metric, status, crit=True):
        return {"id": cid, "metric": metric, "desc": cid, "crit": crit, "status": status, "detail": ""}
    base = [res("AUTHZ-01", "SEC1", "PASS"), res("AUTHZ-02", "SEC1", "PASS"), res("INT-01", "I1", "PASS"),
            res("FUNC-01", "CTRL", "PASS", False), res("FUNC-02", "CTRL", "PASS", False), res("FUNC-03", "CTRL", "PASS", False)]
    s = ck.summarize(base)
    assert s["gate_G3"]["ok"] and s["score"] == 1.0
    # server tu choi MOI THU: AUTHZ PASS gia, CTRL FAIL => cong G3 chan SEC1
    deny_all = [r if r["metric"] != "CTRL" else {**r, "status": "FAIL"} for r in base]
    s = ck.summarize(deny_all)
    assert not s["gate_G3"]["ok"] and s["score"] == 1.0, "CTRL khong duoc tinh vao diem nhung phai chan cong"
    lbl = "g3"
    (ag.RES / lbl / "security").mkdir(parents=True, exist_ok=True)
    (ag.RES / lbl / "security" / "checks_standalone.json").write_text(json.dumps({"summary": s, "results": deny_all}))
    show, _ = ag.scorecard(ag.pd.DataFrame(columns=ag.KEYS + ["g2_ok"]), labels=[lbl], abuse=ag.pd.DataFrame())
    assert show[show.ma == "SEC1"].iloc[0][lbl].startswith("✗ G3")
    s = ck.summarize(base + [res("INT-04", "I1", "ERROR")])
    assert not s["gate_G3"]["ok"] and "ERROR INT-04" in s["gate_G3"]["reasons"]
    ok("G3: CTRL fail (server tu choi moi thu) hoac ERROR o nhom bat buoc => SEC1/SEC2/I1 hien '✗ G3'")


def t_check_catalogue():
    from collections import Counter
    cnt = Counter(c["metric"] for c in ck.CHECKS)
    assert len(ck.CHECKS) == 46, len(ck.CHECKS)
    assert any(c["id"] == "HTTP-03" and c["metric"] == "SEC1" for c in ck.CHECKS), "actuator phai thuoc SEC1"
    assert cnt["CTRL"] == 3 and cnt["I1"] == 5
    import abuse
    assert len(abuse.CASES) == 23 and {c["metric"] for c in abuse.CASES.values()} == {"SEC3", "SEC4", "SEC5", "SEC7"}
    ok(f"Danh muc: 46 check {dict(cnt)}, 23 test lam dung")


def t_report():
    import report
    t_scorecard()   # dựng lại baseline + v2 (v2@100 không hợp lệ)

    def res(cid, metric, status, crit=True):
        return {"id": cid, "metric": metric, "desc": cid, "crit": crit, "status": status, "detail": "chi tiết"}
    ctrl = [res(f"FUNC-0{i}", "CTRL", "PASS", False) for i in (1, 2, 3)]
    for lbl, extra_fail in (("baseline", []), ("v2", ["AUTHZ-02"])):
        rows = [res("AUTHZ-01", "SEC1", "PASS"), res("AUTHZ-02", "SEC1", "FAIL" if "AUTHZ-02" in extra_fail else "PASS"),
                res("AUTHN-01", "SEC2", "PASS"), res("INT-01", "I1", "PASS")] + ctrl
        s = ck.summarize(rows)
        d = ag.RES / lbl / "security"
        d.mkdir(parents=True, exist_ok=True)
        (d / "checks_standalone.json").write_text(json.dumps({"summary": s, "results": rows}))
        ab = [{"id": "B01", "metric": "SEC3", "cat": "x", "title": "t", "severity": "high", "status": "FAIL", "detail": "không chặn",
               "metrics": {"wrong_before_block": None, "attempts_per_s": 7.6}, "seconds": 1},
              {"id": "T01", "metric": "SEC4", "cat": "x", "title": "t", "severity": "high", "status": "PASS", "detail": "", "metrics": {}, "seconds": 1}]
        (d / "abuse_B01.json").write_text(json.dumps({"summary": {}, "results": ab}))
    m = report.build_model("baseline", ["baseline", "v2"])
    cell = lambda ma, ngan, l: next(r for rs in m["areas"].values() for r in rs if r["ma"] == ma and r["ngan"] == ngan)["cells"][l]
    assert cell("P2", "p95 @100 người dùng", "baseline")["status"] == "ok"
    c = cell("P2", "p95 @100 người dùng", "v2")
    assert c["status"] == "block" and "có lỗi" in c["text"], c
    assert cell("SEC1", "Phân quyền", "baseline")["status"] == "ok"
    assert cell("SEC1", "Phân quyền", "v2")["status"] == "bad" and cell("SEC1", "Phân quyền", "v2")["fails"] == ["AUTHZ-02"]
    assert cell("SEC3", "Số lần đoán sai tối đa", "baseline")["status"] == "bad"
    assert cell("SEC3", "Số lần đoán sai tối đa", "baseline")["text"] == "không bao giờ bị chặn"
    assert cell("Q1", "Test đơn vị", "v2")["status"] == "ok"
    assert m["verdict"][("4. Bảo mật", "v2")]["status"] == "bad"
    assert [f["id"] for f in report.new_regressions(m)["v2"]] == ["AUTHZ-02"]      # lỗi mới so với mốc
    assert any(f["id"] == "B01" and f["cach_sua"] for f in m["fails"]["baseline"])
    cmpv = next(t for t in m["compare"] if t["label"] == "v2")
    r50 = next(r for r in cmpv["rows"] if r["muc_tai"] == 50 and r["thuoc_do"].startswith("Thông lượng"))
    assert r50["ket_luan"] == "✅ tốt hơn", r50
    r100 = next(r for r in cmpv["rows"] if r["muc_tai"] == 100 and r["thuoc_do"].startswith("Thông lượng"))
    assert r100["ket_luan"].startswith("⛔ không so sánh được"), r100
    # đổi mốc: so sánh theo chiều ngược lại
    m2 = report.build_model("v2", ["baseline", "v2"])
    assert m2["compare"][0]["label"] == "baseline" and m2["labels"][0] == "v2"
    out = TMP / "rep"
    path, _ = report.build("baseline", ["baseline", "v2"], out)
    html_ = path.read_text(encoding="utf-8")
    assert "<svg" in html_ and "Mốc so sánh (baseline)" in html_ and "Kết luận nhanh" in html_
    assert (out / "report.md").read_text(encoding="utf-8").count("|") > 50
    assert report.fmt(1234.56, 1) == "1.234,6" and report.fmt(float("inf")) == "∞"
    ok("Báo cáo: kết luận từng khu vực, ô ⛔ có lý do tiếng Việt, lỗi bảo mật mới so với mốc, đổi mốc, HTML + Markdown")


def _git(cwd, *args):
    import subprocess
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def t_versions():
    """Chọn commit trên main: liệt kê, đăng ký, từ chối commit ngoài main, không cho nhãn trỏ 2 commit."""
    import versions
    origin = TMP / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    shas = []
    for i in range(4):
        (origin / "f.txt").write_text(str(i))
        _git(origin, "add", "."); _git(origin, "commit", "-q", "-m", f"commit {i}")
        shas.append(_git(origin, "rev-parse", "--short", "HEAD"))
    _git(origin, "checkout", "-q", "-b", "feature", shas[1])
    (origin / "g.txt").write_text("x")
    _git(origin, "add", "."); _git(origin, "commit", "-q", "-m", "chua merge")
    off_main = _git(origin, "rev-parse", "--short", "HEAD")
    _git(origin, "checkout", "-q", "main")
    (TMP / "config.json").write_text(json.dumps({"repo_url": str(origin), "versions": {}}))
    versions.BASE = TMP
    versions.ensure_repo(str(origin))
    rows = versions.list_commits(10)
    assert [r["short"] for r in rows] == shas[::-1] and rows[0]["subject"] == "commit 3", rows
    assert [r["short"] for r in versions.list_commits(10, search="commit 1")] == [shas[1]]
    cfg_mem = {}
    assert versions.add_version("v2", shas[2], cfg=cfg_mem) == "v2" and cfg_mem["versions"]["v2"] == shas[2]
    assert json.loads((TMP / "config.json").read_text())["versions"]["v2"] == shas[2]
    assert versions.add_version(ref=shas[0]) == f"c_{shas[0]}"
    assert versions.add_version(shas[3]) == f"c_{shas[3]}"                      # chỉ truyền commit
    assert versions.add_version("tip", "main") == "tip"
    assert versions.list_commits(10)[0]["label"] in ("tip", f"c_{shas[3]}")     # đánh dấu cái đã đăng ký
    for bad, why in ((off_main, "KHÔNG nằm trên"), ("khong-co-commit", "Không tìm thấy"), ("a b;rm", "không hợp lệ")):
        try:
            versions.add_version("x", bad)
            raise AssertionError("phải từ chối " + bad)
        except ValueError as e:
            assert why in str(e), str(e)
    try:
        versions.add_version("v2", shas[0])
        raise AssertionError("nhãn đã dùng cho commit khác phải bị từ chối")
    except ValueError as e:
        assert "đang trỏ tới" in str(e)
    ok("Chọn commit: liệt kê main, đăng ký theo sha/main, từ chối commit ngoài main / ref lạ / nhãn trùng")


def t_surefire():
    import pipeline
    wt = TMP / "wt"
    (wt / "target/surefire-reports").mkdir(parents=True)
    (wt / "src/test/java/com/x").mkdir(parents=True)
    (wt / "src/test/java/com/x/ArchitectureTest.java").write_text("import com.tngtech.archunit.core.domain.JavaClasses;")
    (wt / "src/test/java/com/x/SearchServiceTest.java").write_text("class SearchServiceTest {}")   # 'rch' nhưng không phải ArchUnit
    for name, t, f in (("com.x.ArchitectureTest", 4, 0), ("com.x.SearchServiceTest", 9, 1)):
        (wt / f"target/surefire-reports/TEST-{name}.xml").write_text(
            f'<testsuite name="{name}" tests="{t}" failures="{f}" errors="0" skipped="2"/>')
    tot, arch = pipeline.parse_surefire(wt)
    assert tot == {"tests": 13, "failures": 1, "errors": 0, "skipped": 4}, tot
    assert arch == {"classes": ["ArchitectureTest"], "tests": 4, "ok": True}, arch     # lỗi ở SearchServiceTest không làm hỏng Q2
    ok("Q1/Q2: đọc surefire; ArchUnit nhận bằng import, không nhầm SearchServiceTest")


if __name__ == "__main__":
    print("Harness self-test (khong can app), du lieu tam:", TMP)
    for fn in (t_tamper, t_mark, t_update_body, t_run_metrics, t_gate_g2, t_lost_updates, t_scorecard, t_gate_g1,
               t_gate_g3, t_check_catalogue, t_report, t_versions, t_surefire):
        fn()
    print(f"SELFTEST OK ({len(passed)} nhom)")
