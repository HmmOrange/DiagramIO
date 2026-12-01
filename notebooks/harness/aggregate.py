"""Tong hop ket qua theo THANG DO (P1..Q3) + CONG HOP LE (G1..G3).

CONG (gate) = dieu kien tien quyet de mot con so duoc PHEP doc / so sanh. Khong dat cong thi con so
van duoc ghi lai nhung hien la "✗ Gx (ly do)" thay vi gia tri, va bi loai khoi bang so sanh.
  G1 build/test  : build thanh cong, mvn test exit 0, >= 1 test, 0 failure, 0 error           (Q1)
  G2 lan do tai  : moi lan lap cua cau hinh: 0 loi (P5), Locust exit 0, co request, Locust khong
                   bao hoa CPU (client_bound)  => P1-P4, R1-R7, S1, S2, S4, S5 chi hop le khi dat
  G3 bo bao mat  : 3 check doi chung (CTRL) PASS va khong co ERROR trong nhom bat buoc       => SEC1, SEC2, SEC6, I1

Luong du lieu: run (1 thu muc) -> run_metrics -> load_runs (DataFrame) -> aggregate (trung vi theo cau hinh)
-> scorecard (1 dong / thuoc do) -> compare (so voi baseline, chi khi ca hai ben dat cong) -> report.
"""
import json
import math
import os
import pathlib
import re

import numpy as np
import pandas as pd

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/bench"))
RES = BASE / "results"
REPORT = RES / "_report"
KEYS = ["label", "scenario", "tag", "seed", "instances", "cpus_key", "users"]
nan = float("nan")
CLIENT_BOUND_PCT = 85.0       # % CPU moi process Locust => may do la nut that
R7_MIN_WINDOW_S = 600         # R7 chi co nghia khi cua so do >= 10 phut

DIRECTION = {"rps": "up", "p50": "down", "p95": "down", "p99": "down", "fail_pct": "down",
             "cpu_ms_per_req": "down", "sql_per_req": "down", "avg_bytes": "down", "app_rss_max": "down",
             "startup_s": "down", "db_growth_kb_per_req": "down", "gc_pause_ms": "down", "ok_per_s": "up"}


# ================================================================== 1 run -> 1 dong
def _num(x):
    v = pd.to_numeric(x, errors="coerce")
    return float(v) if pd.notna(v) else nan


def window_requests(hist_csv, t0, t1):
    """So request trong [t0, t1] tu locust_stats_history.csv (dong Aggregated, cot Total Request Count).
    Bo qua phan truoc lan reset-stats cuoi. Tra ve (n, t0_hieu_dung, t1_hieu_dung) hoac None."""
    p = pathlib.Path(hist_csv)
    if not p.exists():
        return None
    h = pd.read_csv(p)
    h = h[h["Name"] == "Aggregated"].sort_values("Timestamp")
    if h.empty:
        return None
    ts, c = h["Timestamp"].to_numpy(float), h["Total Request Count"].to_numpy(float)
    drops = np.where(np.diff(c) < 0)[0]
    if len(drops):
        k = drops[-1] + 1
        ts, c = ts[k:], c[k:]
    t0e = max(t0, ts[0])
    i0, i1 = np.searchsorted(ts, t0e, "right") - 1, np.searchsorted(ts, t1, "right") - 1
    if i1 <= i0:
        return None
    return float(c[i1] - c[i0]), float(ts[i0]), float(ts[i1])


def parse_gc(files, u0, u1):
    """R6: tong thoi gian pause (ms) co uptime trong [u0, u1]."""
    tot, n = 0.0, 0
    for f in files:
        for line in pathlib.Path(f).read_text().splitlines():
            g = re.match(r"\[(\d+\.\d+)s\].*Pause.*?(\d+\.\d+)ms\s*$", line)
            if g and u0 <= float(g.group(1)) <= u1:
                tot += float(g.group(2))
                n += 1
    return tot, n


def run_metrics(d):
    d = pathlib.Path(d)
    meta = json.loads((d / "meta.json").read_text())
    m = {k: meta.get(k) for k in ("label", "scenario", "tag", "seed", "instances", "users", "run", "startup_s", "commit",
                                  "duration", "locust_exit")}
    m["cpus_key"] = json.dumps(meta["cpus"], sort_keys=True) if meta.get("cpus") else "free"
    m["processes"] = meta.get("processes", 1)
    st = pd.read_csv(d / "locust_stats.csv")
    real = st[(st["Type"] != "HOT") & (st["Name"] != "Aggregated")]
    if meta["scenario"] == "hot":
        ev = {r["Name"]: int(r["Request Count"]) for _, r in st[st["Type"] == "HOT"].iterrows()}
        ok, cf, stale = ev.get("put_ok", 0), ev.get("put_conflict", 0), ev.get("put_stale_accepted", 0)
        dur = meta["t_locust_end"] - meta["t_locust_start"]
        m.update(hot_ok=ok, hot_conflict=cf, hot_stale_accepted=stale,
                 conflict_rate=100 * cf / (ok + cf) if ok + cf else nan, ok_per_s=ok / dur if dur else nan,
                 requests=int(real["Request Count"].sum()), failures=int(real["Failure Count"].sum()))
        put = real[real["Name"].str.contains("put")]
        if len(put):
            m.update(p50=_num(put["50%"].iloc[0]), p95=_num(put["95%"].iloc[0]), p99=_num(put["99%"].iloc[0]))
        h = meta.get("hot") or {}
        if h and h.get("before") is not None:
            # cong thuc thang do: gap = (version sau - truoc) - so PUT 200 client dem duoc
            #   gap < 0: client dem nhieu PUT thanh cong hon so lan version tang => co PUT bi ghi de = MAT CAP NHAT
            #   gap > 0: server commit nhieu hon client dem (response chua kip ve khi dung Locust) => dem thieu, KHONG phai mat
            gap = (h["after"] - h["before"]) - ok
            m["lost_updates_formula"] = gap
            m["uncounted_commits"] = max(gap, 0)
            # + PUT 200 voi version tra ve != version gui + 1 (server ghi de nguyen tu, cong thuc tren khong thay duoc)
            m["lost_updates"] = max(-gap, 0) + stale
            m["hot_stale_accepted"] = stale
        m["rps"] = m["requests"] / dur if dur else nan
    else:
        a = st[st["Name"] == "Aggregated"].iloc[0]
        m.update(requests=int(a["Request Count"]), failures=int(a["Failure Count"]), rps=_num(a["Requests/s"]),
                 p50=_num(a["50%"]), p95=_num(a["95%"]), p99=_num(a["99%"]), avg_bytes=_num(a["Average Content Size"]))
        m["login_rows"] = int(real["Name"].str.contains("auth/login").sum()) if meta["scenario"] in ("core", "readheavy") else 0
    m["fail_pct"] = 100 * m["failures"] / m["requests"] if m["requests"] else nan
    for _, r in real.iterrows():
        m[f"p95::{r['Name']}"] = _num(r["95%"])

    # ---- cua so do chung cho R1/R6/R7: tu het ramp-up den het Locust, canh theo history
    t0, t1 = meta["t_measure_start"], meta["t_locust_end"]
    w = window_requests(d / "locust_stats_history.csv", t0, t1)
    n_win = None
    if w and meta["scenario"] != "hot":
        n_win, t0, t1 = w
    m["window_s"] = t1 - t0
    try:
        res = pd.read_csv(d / "res.csv")
        win = res[(res.t >= t0) & (res.t <= t1)]
        if len(win) >= 3:
            dt = win.t.diff().fillna(1.0).clip(upper=3.0)
            cpu_s = ((win.app_cpu + win.pg_cpu) / 100 * dt).sum()
            n = n_win if n_win else m["requests"]
            m["cpu_ms_per_req"] = cpu_s * 1000 / n if n else nan                                   # R1
            for c in ("app_cpu", "pg_cpu", "lc_cpu", "sys_cpu"):
                m[c + "_mean"] = float(win[c].mean())
            m["app_rss_max"] = float(win.app_rss_mb.max())                                          # R4
            m["pg_rss_max"] = float(win.pg_rss_mb.max())
            m["rss_slope_mb_min"] = float(np.polyfit((win.t - win.t.iloc[0]) / 60, win.app_rss_mb, 1)[0])  # R7
            m["client_bound"] = bool(m["lc_cpu_mean"] / max(m["processes"], 1) >= CLIENT_BOUND_PCT)
    except FileNotFoundError:
        pass
    try:                                                                                             # R6
        u0, u1 = t0 - meta["t_app_start"], t1 - meta["t_app_start"]
        m["gc_pause_ms"], m["gc_count"] = parse_gc(d.glob("gc_*.log"), u0, u1)
    except Exception:
        pass
    try:                                                                                             # R2
        s = json.loads((d / "sql.json").read_text())
        if "calls" in s and m["requests"]:
            m["sql_per_req"] = s["calls"] / m["requests"]
            m["sql_stmt_per_req"] = s.get("statements", nan) / m["requests"]
    except Exception:
        pass
    if meta.get("db_bytes_before") is not None and meta.get("db_bytes_after") is not None and m["requests"]:
        m["db_growth_kb_per_req"] = (meta["db_bytes_after"] - meta["db_bytes_before"]) / 1024 / m["requests"]  # R5

    # ---- cong G2 cho lan chay nay
    why = []
    if not m["requests"]:
        why.append("0 request")
    if m["failures"]:
        why.append(f"loi {m['fail_pct']:.2f}%")
    if m.get("locust_exit") not in (0, None):
        why.append(f"locust exit {m['locust_exit']}")
    if m.get("client_bound"):
        why.append("Locust bao hoa CPU")
    m["g2_ok"], m["g2_why"] = not why, "; ".join(why)
    return m


def load_runs():
    rows = []
    for meta in RES.glob("*/*/u*/run*/meta.json"):
        try:
            rows.append(run_metrics(meta.parent))
        except Exception as e:
            print("bo qua", meta.parent, type(e).__name__, e)
    return pd.DataFrame(rows)


def aggregate(df):
    """Trung vi theo cau hinh. g2_ok = TAT CA lan lap deu dat G2."""
    if df.empty:
        return df
    df = df.copy()
    df["tag"] = df["tag"].fillna("")
    num = [c for c in df.select_dtypes("number").columns if c not in KEYS + ["run", "locust_exit"]]
    g = df.groupby(KEYS, dropna=False)
    a = g[num].median()
    a["n_runs"] = g.size()
    for c in ("rps", "p95", "cpu_ms_per_req"):
        if c in df:
            a[f"spread_{c}"] = g[c].agg(lambda s: (s.max() - s.min()) / s.median() * 100 if s.median() else nan)
    a["client_bound"] = g["client_bound"].agg(lambda s: bool(s.fillna(False).astype(bool).any())) if "client_bound" in df else False
    a["g2_ok"] = g["g2_ok"].agg(lambda s: bool(s.all()))
    a["g2_why"] = g["g2_why"].agg(lambda s: " | ".join(sorted({x for x in s if x})))
    for c in ("lost_updates", "uncounted_commits", "fail_pct", "failures"):   # bat bien / cong: lan lap te nhat, khong lay trung vi
        if c in df:
            a[c] = g[c].max()
    return a.reset_index()


# ================================================================== build / test / bao mat
def _read_json(p):
    try:
        return json.loads(pathlib.Path(p).read_text())
    except Exception:
        return None


def load_build(label):
    return _read_json(RES / label / "build.json") or {}


def load_tests(label):
    return _read_json(RES / label / "tests.json") or {}


def gate_g1(label):
    t = load_tests(label)
    if not t:
        return False, "chua chay test"
    why = []
    if t.get("returncode") not in (0,):
        why.append(f"mvn exit {t.get('returncode')}")
    if not t.get("tests"):
        why.append("0 test (compile loi?)")
    if t.get("failures") or t.get("errors"):
        why.append(f"{t.get('failures', 0)} failure, {t.get('errors', 0)} error")
    return not why, "; ".join(why)


def load_checks():
    rows = []
    for f in list(RES.glob("*/security/checks*.json")) + list(RES.glob("*/*/u*/run*/checks_post.json")):
        j = _read_json(f)
        if not j:
            continue
        rows.append({"label": f.relative_to(RES).parts[0], "source": "post-load" if f.name == "checks_post.json" else "standalone",
                     "mtime": f.stat().st_mtime, "summary": j["summary"], "results": j["results"]})
    return pd.DataFrame(rows)


def _latest(checks, label, source):
    if checks is None or not len(checks):
        return None
    q = checks[(checks.label == label) & (checks.source == source)]
    return q.sort_values("mtime").iloc[-1] if len(q) else None


def load_abuse():
    """results/<label>/security/abuse_*.json; moi (label, id) lay ket qua moi nhat."""
    best = {}
    for f in sorted(RES.glob("*/security/abuse_*.json"), key=lambda p: p.stat().st_mtime):
        j = _read_json(f)
        if not j:
            continue
        label = f.relative_to(RES).parts[0]
        for r in j.get("results", []):
            best[(label, r["id"])] = {"label": label, **r}
    return pd.DataFrame(best.values())


def abuse_metric(ab, label, cid, key):
    q = ab[(ab.label == label) & (ab.id == cid)] if len(ab) else ab
    if not len(q):
        return nan
    v = (q.iloc[0].get("metrics") or {}).get(key, "__none__")
    if v == "__none__":
        return nan
    return float("inf") if v is None else float(v)


def pass_rate(rows):
    """(PASS/(PASS+FAIL) %, so PASS, so tinh diem, [id FAIL])."""
    sc = [r for r in rows if r["status"] in ("PASS", "FAIL")]
    p = sum(r["status"] == "PASS" for r in sc)
    return (100 * p / len(sc) if sc else nan), p, len(sc), [r["id"] for r in rows if r["status"] == "FAIL"]


# ================================================================== scorecard
class V:
    """Gia tri mot o scorecard: so (v), hoac ly do khong hop le (why), hoac chua do (ca hai None)."""

    def __init__(self, v=nan, why=None, text=None):
        self.v, self.why, self.text = v, why, text

    def show(self):
        if self.why:
            return f"✗ {self.why}"
        if self.text is not None:
            return self.text
        if self.v is None or (isinstance(self.v, float) and math.isnan(self.v)):
            return "—"
        if isinstance(self.v, float) and math.isinf(self.v):
            return "∞"
        return f"{self.v:.2f}" if abs(self.v) < 1000 else f"{self.v:,.0f}"


def _rows(a, label, scenario, users=None, tag="", seed="small", instances=1, cpus="free"):
    q = a[(a.label == label) & (a.scenario == scenario) & (a.tag == tag) & (a.seed == seed)
          & (a.instances == instances) & (a.cpus_key == cpus)]
    return q if users is None else q[q.users == users]


def pick(a, label, scenario, users, col, gated=True, **kw):
    q = _rows(a, label, scenario, users, **kw)
    if not len(q) or col not in q:
        return V()
    r = q.iloc[0]
    if gated and not r["g2_ok"]:
        return V(why=f"G2: {r['g2_why']}")
    return V(float(r[col]) if pd.notna(r[col]) else nan)


class Ctx:
    def __init__(self, a, checks=None, abuse=None):
        self.a, self.checks = a, checks if checks is not None else load_checks()
        self.abuse = abuse if abuse is not None else load_abuse()


# ---- tung thuoc do: fn(ctx, label) -> V
def m_p1(c, l):
    q = _rows(c.a, l, "core")
    if not len(q):
        return V()
    ok = q[q.g2_ok]
    if not len(ok):
        return V(why="G2: khong muc tai nao hop le")
    r = ok.sort_values("rps").iloc[-1]
    return V(float(r.rps), text=f"{r.rps:.1f} @{int(r.users)}u")


def m_p5(c, l):
    q = _rows(c.a, l, "core")
    return V(float(q.fail_pct.max())) if len(q) else V()


def m_s1(c, l):
    q = _rows(c.a, l, "core")
    ok = q[q.g2_ok].sort_values("users")
    if not len(ok):
        return V() if not len(q) else V(why="G2: khong muc tai nao hop le")
    peak = ok.rps.max()
    sat = ok[ok.rps >= 0.95 * peak].users.min()
    return V(float(sat), text=f"bao hoa ~{int(sat)}u (≥95% dinh), muc do: {', '.join(str(int(u)) for u in ok.users)}")


def m_s2(seed):
    return lambda c, l: pick(c.a, l, "readheavy", 50, "p95", seed=seed)


def m_s2_ratio(c, l):
    lg, tn = m_s2("large")(c, l), m_s2("tiny")(c, l)
    if lg.why or tn.why:
        return V(why=lg.why or tn.why)
    return V(lg.v / tn.v if tn.v else nan)


def _cpu_key(a, label, tag):
    q = a[(a.label == label) & (a.tag == tag) & (a.scenario == "core")]
    return q.cpus_key.iloc[0] if len(q) else "free"


def m_s4(k, users):
    def f(c, l):
        r1 = pick(c.a, l, "core", users, "rps", tag="app1", cpus=_cpu_key(c.a, l, "app1"))
        rk = pick(c.a, l, "core", users, "rps", tag=f"app{k}", cpus=_cpu_key(c.a, l, f"app{k}"))
        if r1.why or rk.why:
            return V(why=r1.why or rk.why)
        return V(rk.v / (k * r1.v) if r1.v and not math.isnan(rk.v) else nan)
    return f


def m_s5(c, l):
    q1 = c.a[(c.a.label == l) & (c.a.tag == "x1") & (c.a.scenario == "core")]
    q2 = c.a[(c.a.label == l) & (c.a.tag == "x2") & (c.a.scenario == "core")]
    if not len(q1) or not len(q2):
        return V()
    if not (q1.g2_ok.all() and q2.g2_ok.all()):
        return V(why="G2")
    return V(float(q2.rps.iloc[0]) / (2 * float(q1.rps.iloc[0])))


def m_r7(c, l):
    """Uu tien lan chay 'soak' (buoc 8.3); lan do thuong 3 phut chi la nhieu."""
    q = c.a[(c.a.label == l) & (c.a.scenario == "core") & c.a.tag.isin(["soak", ""])]
    if not len(q):
        return V()
    long_ = q[q.window_s >= R7_MIN_WINDOW_S].sort_values("window_s")
    if not len(long_):
        return V(text=f"☆ can lan do >= {R7_MIN_WINDOW_S // 60} phut (buoc 8.3); dai nhat hien co {q.window_s.max():.0f}s")
    r = long_.iloc[-1]
    if not r["g2_ok"]:
        return V(why=f"G2: {r['g2_why']}")
    return V(float(r["rss_slope_mb_min"]), text=f"{r['rss_slope_mb_min']:.2f} (@{int(r['users'])}u, {r['window_s'] / 60:.0f} phut)")


def m_lost(users):
    def f(c, l):
        q = _rows(c.a, l, "hot", users)
        if not len(q) or "lost_updates" not in q:
            return V()
        v = float(q.lost_updates.iloc[0])
        unc = float(q.uncounted_commits.iloc[0]) if "uncounted_commits" in q else 0.0
        note = f" (+{unc:.0f} commit client chua kip dem)" if unc else ""
        return V(v, text=f"{v:.0f} {'✓' if v == 0 else '✗ VI PHAM BAT BIEN'}{note}")
    return f


def _checks_rows(c, l, metric, source="standalone", crit_only=False):
    r = _latest(c.checks, l, source)
    if r is None:
        return None, None
    rows = [x for x in r["results"] if x["metric"] == metric and (x["crit"] or not crit_only)]
    return rows, r["summary"]


def m_checks(metric, gated):
    def f(c, l):
        rows, s = _checks_rows(c, l, metric)
        if rows is None:
            return V()
        if gated and not s["gate_G3"]["ok"]:
            return V(why="G3: " + "; ".join(s["gate_G3"]["reasons"])[:80])
        pct, p, n, failed = pass_rate(rows)
        return V(pct, text=f"{pct:.0f}% ({p}/{n})" + (f" FAIL: {', '.join(failed)}" if failed else ""))
    return f


def m_abuse(metric, extra_checks=None):
    """Ty le dat nhom abuse (+ check hop den cung ma, neu co)."""
    def f(c, l):
        rows = []
        if len(c.abuse):
            rows += c.abuse[(c.abuse.label == l) & (c.abuse.metric == metric)].to_dict("records")
        if extra_checks:
            cr, _ = _checks_rows(c, l, extra_checks)
            rows += cr or []
        if not rows:
            return V()
        pct, p, n, failed = pass_rate(rows)
        info = sum(r["status"] == "INFO" for r in rows)
        return V(pct, text=f"{pct:.0f}% ({p}/{n})" + (f" FAIL: {', '.join(failed)}" if failed else "") + (f"; INFO {info}" if info else ""))
    return f


def m_sec6(c, l):
    post, base = _latest(c.checks, l, "post-load"), _latest(c.checks, l, "standalone")
    if post is None:
        return V()
    s = post["summary"]
    if not s["gate_G3"]["ok"]:
        return V(why="G3 sau tai: " + "; ".join(s["gate_G3"]["reasons"])[:80])
    pct = 100 * s["critical_pass"] / s["critical_total"] if s["critical_total"] else nan
    newf = sorted({f["id"] for f in s["failed"]} - ({f["id"] for f in base["summary"]["failed"]} if base is not None else set()))
    return V(pct, text=f"{pct:.0f}% ({s['critical_pass']}/{s['critical_total']})" + (f" MOI FAIL sau tai: {', '.join(newf)}" if newf else ""))


def m_sec8(c, l):
    r = _latest(c.checks, l, "standalone")
    if r is None:
        return V()
    s = r["summary"]
    crit = [f["id"] for f in s["failed"] if f["crit"]]
    other = [f["id"] for f in s["failed"] if not f["crit"]]
    return V(100 * s["score"] if s["score"] is not None else nan,
             text=f"{100 * (s['score'] or 0):.0f}% | FAIL bat buoc: {', '.join(crit) or '-'} | FAIL khac: {', '.join(other) or '-'}")


def m_q1(c, l):
    t = load_tests(l)
    if not t:
        return V()
    ok, why = gate_g1(l)
    txt = f"{t.get('tests', 0)} test, {t.get('failures', 0)} fail, {t.get('errors', 0)} err, {t.get('skipped', 0)} skip"
    if t.get("skipped_note"):
        txt += f" ({t['skipped_note']})"
    return V(1.0 if ok else 0.0, text=("✓ " if ok else "✗ ") + txt)


def m_q2(c, l):
    a = (load_tests(l) or {}).get("archunit")
    if not a:
        return V()
    return V(1.0 if a["ok"] else 0.0, text=("✓ " if a["ok"] else "✗ ") + f"{a['tests']} rule, lop: {', '.join(a['classes']) or '(khong tim thay)'}")


def m_build(key):
    return lambda c, l: V(float(load_build(l)[key])) if key in load_build(l) else V()


def m_g1(c, l):
    ok, why = gate_g1(l)
    return V(text="✓ dat" if ok else f"✗ {why}")


def m_startup(c, l):
    q = _rows(c.a, l, "core")
    return V(float(q.startup_s.median())) if len(q) else V()


# (ma, ten, don vi, tot hon, muc, ham)
METRICS = [
    ("G1", "Cong build/test", "", "dat", "cong", m_g1),
    ("P1", "Throughput dinh (muc tai hop le cao nhat)", "req/s", "cao", "★★★", m_p1),
    ("P2", "p95 @10 user", "ms", "thap", "★★★", lambda c, l: pick(c.a, l, "core", 10, "p95")),
    ("P2", "p95 @50 user (SO CHINH)", "ms", "thap", "★★★", lambda c, l: pick(c.a, l, "core", 50, "p95")),
    ("P2", "p95 @100 user", "ms", "thap", "★★★", lambda c, l: pick(c.a, l, "core", 100, "p95")),
    ("P3", "p50 @1 user (khong hang doi)", "ms", "thap", "★★★", lambda c, l: pick(c.a, l, "core", 1, "p50")),
    ("P4", "p99 @50 user", "ms", "thap", "★★", lambda c, l: pick(c.a, l, "core", 50, "p99")),
    ("P4", "p99 @100 user", "ms", "thap", "★★", lambda c, l: pick(c.a, l, "core", 100, "p99")),
    ("P5", "Ti le loi (max cac muc tai) = CONG G2", "%", "thap", "cong", m_p5),
    ("R1", "CPU-ms / request @50 (java+pg)", "ms CPU", "thap", "★★★", lambda c, l: pick(c.a, l, "core", 50, "cpu_ms_per_req")),
    ("R2", "So cau SQL / request @50 (tat ca)", "cau", "thap", "★★★", lambda c, l: pick(c.a, l, "core", 50, "sql_per_req")),
    ("R2", "So cau SQL / request @50 (bo BEGIN/COMMIT/SET)", "cau", "thap", "★★★", lambda c, l: pick(c.a, l, "core", 50, "sql_stmt_per_req")),
    ("R3", "Byte / response @50", "byte", "thap", "★★", lambda c, l: pick(c.a, l, "core", 50, "avg_bytes")),
    ("R4", "RSS dinh cua Java @100", "MB", "thap", "★★", lambda c, l: pick(c.a, l, "core", 100, "app_rss_max")),
    ("R5", "Tang dung luong DB / request @50", "KB", "thap", "★★", lambda c, l: pick(c.a, l, "core", 50, "db_growth_kb_per_req")),
    ("R6", "Tong GC pause trong cua so do @100", "ms", "thap", "★★", lambda c, l: pick(c.a, l, "core", 100, "gc_pause_ms")),
    ("R7", "Do doc RSS @100", "MB/phut", "thap", "☆", m_r7),
    ("R8", "Thoi gian khoi dong", "s", "thap", "☆", m_startup),
    ("R8", "Kich thuoc jar", "MB", "thap", "☆", m_build("jar_mb")),
    ("S1", "Diem bao hoa (duong cong tai)", "user", "cao", "★★★", m_s1),
    ("S2", "readheavy @50: p95 seed tiny", "ms", "thap", "★★★", m_s2("tiny")),
    ("S2", "readheavy @50: p95 seed large", "ms", "thap", "★★★", m_s2("large")),
    ("S2", "He so xuong cap theo du lieu (large/tiny)", "x", "thap", "★★★", m_s2_ratio),
    ("S3", "Cap nhat bi MAT @10 (bat buoc = 0)", "lan", "= 0", "★★★", m_lost(10)),
    ("S3", "Cap nhat bi MAT @50 (bat buoc = 0)", "lan", "= 0", "★★★", m_lost(50)),
    ("S3", "Cap nhat thanh cong / s @50", "req/s", "cao", "★★", lambda c, l: pick(c.a, l, "hot", 50, "ok_per_s")),
    ("S3", "Ti le 409 @50", "%", "thong tin", "★★", lambda c, l: pick(c.a, l, "hot", 50, "conflict_rate")),
    ("S4", "Hieu suat mo rong doc k=2: RPS(2)/(2·RPS(1))", "0-1", "cao", "★★", m_s4(2, 100)),
    ("S5", "Hieu suat mo rong ngang 2 ban app", "0-1", "cao", "☆", m_s5),
    ("SEC1", "Phan quyen (AUTHZ + actuator)", "%", "cao", "★★★", m_checks("SEC1", True)),
    ("SEC2", "Xac thuc (AUTHN)", "%", "cao", "★★★", m_checks("SEC2", True)),
    ("SEC3", "Chong lam dung B01-B10 (+AUTHN-10)", "%", "cao", "★★★", m_abuse("SEC3", "SEC3")),
    ("SEC3", "B01: so lan SAI truoc khi bi chan (∞ = khong chan)", "lan", "thap", "★★★",
     lambda c, l: V(abuse_metric(c.abuse, l, "B01", "wrong_before_block"))),
    ("SEC3", "B01: toc do doan mat khau toi da", "lan/s", "thap", "★★★", lambda c, l: V(abuse_metric(c.abuse, l, "B01", "attempts_per_s"))),
    ("SEC3", "B04: so request qua mat bang IP gia (/8)", "req", "thap", "★★★", lambda c, l: V(abuse_metric(c.abuse, l, "B04", "bypassed"))),
    ("SEC4", "Tan cong token T01-T04", "%", "cao", "★★", m_abuse("SEC4")),
    ("SEC5", "Dau vao & robustness (INPUT + D01-D06)", "%", "cao", "★★", m_abuse("SEC5", "SEC5")),
    ("SEC6", "Nhom bat buoc sau khi chiu tai", "%", "cao", "★★", m_sec6),
    ("SEC7", "Header (HTTP-01/02 + H01-H03)", "%", "cao", "☆", m_abuse("SEC7", "SEC7")),
    ("SEC8", "Diem tong khong trong so + danh sach FAIL", "%", "cao", "☆", m_sec8),
    ("I1", "Toan ven INT-01..05", "%", "cao", "★★★", m_checks("I1", True)),
    ("Q1", "Test don vi/MockMvc (= CONG G1)", "", "dat", "cong", m_q1),
    ("Q2", "ArchUnit", "", "dat", "★★★", m_q2),
    ("Q3", "Thoi gian build (am, sau khi da co dependency)", "s", "thap", "☆", m_build("build_s_warm")),
]


def scorecard(a, checks=None, labels=None, abuse=None):
    """Tra ve (bang hien thi: chuoi, bang so: float). Moi dong = 1 thuoc do trong thang do."""
    labels = labels or (sorted(a.label.unique(), key=lambda x: (x != "baseline", x)) if len(a) else [])
    ctx = Ctx(a, checks, abuse)
    show, num = [], []
    for code, name, unit, better, lvl, fn in METRICS:
        base = {"ma": code, "thuoc_do": name, "don_vi": unit, "tot_hon": better, "muc": lvl}
        vals = {}
        for l in labels:
            try:
                vals[l] = fn(ctx, l)
            except Exception as e:
                vals[l] = V(text=f"(loi tong hop: {type(e).__name__})")
        show.append({**base, **{l: v.show() for l, v in vals.items()}})
        num.append({**base, **{l: (nan if v.why else v.v) for l, v in vals.items()}})
    return pd.DataFrame(show), pd.DataFrame(num)


# ================================================================== so sanh voi baseline
def compare(a, base="baseline", metrics=("rps", "p50", "p95", "p99", "cpu_ms_per_req", "sql_per_req", "avg_bytes", "fail_pct"),
            floor_pct=3.0):
    """Chi so sanh cau hinh ma CA HAI ben dat G2 va ca hai nhan dat G1. Chenh lech <= max(3%, do phan tan) = 'trong nhieu'."""
    rows = []
    k2 = [k for k in KEYS if k != "label"]
    b = a[a.label == base].set_index(k2)
    g1 = {l: gate_g1(l) for l in a.label.unique()}
    for _, r in a[a.label != base].iterrows():
        key = tuple(r[k] for k in k2)
        if key not in b.index:
            continue
        br = b.loc[key]
        skip = []
        if not g1[base][0]:
            skip.append(f"G1 {base}")
        if not g1[r["label"]][0]:
            skip.append(f"G1 {r['label']}")
        if not br["g2_ok"]:
            skip.append(f"G2 {base}: {br['g2_why']}")
        if not r["g2_ok"]:
            skip.append(f"G2 {r['label']}: {r['g2_why']}")
        for m in metrics:
            if m not in a or pd.isna(r.get(m)) or pd.isna(br.get(m)):
                continue
            row = {"label": r["label"], "scenario": r["scenario"], "tag": r["tag"], "seed": r["seed"], "users": r["users"],
                   "metric": m, "baseline": br[m], "value": r[m]}
            if skip and m != "fail_pct":
                rows.append({**row, "delta_%": nan, "noise_%": nan, "verdict": "khong so sanh (" + "; ".join(skip) + ")"})
                continue
            d = (r[m] - br[m]) / br[m] * 100 if br[m] else (0.0 if r[m] == br[m] else nan)
            noise = max(floor_pct, r.get(f"spread_{m}", 0) or 0, br.get(f"spread_{m}", 0) or 0)
            up = DIRECTION.get(m, "down") == "up"
            if math.isnan(d):
                v = ("tot hon" if (r[m] > br[m]) == up else "te hon")
            else:
                v = "trong nhieu" if abs(d) <= noise else ("tot hon" if ((d > 0) if up else (d < 0)) else "te hon")
            rows.append({**row, "delta_%": d, "noise_%": noise, "verdict": v})
    return pd.DataFrame(rows)


# ================================================================== theo tung case (chan doan)
def api_rows(rundir):
    st = pd.read_csv(pathlib.Path(rundir) / "locust_stats.csv")
    st = st[st["Name"] != "Aggregated"]
    cols = {"Type": "method", "Name": "api", "Request Count": "n", "Failure Count": "loi", "50%": "p50", "95%": "p95",
            "99%": "p99", "Requests/s": "rps", "Average Content Size": "bytes"}
    out = st[list(cols)].rename(columns=cols)
    for c in ("p50", "p95", "p99", "rps", "bytes"):
        out[c] = pd.to_numeric(out[c], errors="coerce").round(1)
    return out


def failure_rows(rundir):
    f = pathlib.Path(rundir) / "locust_failures.csv"
    if not f.exists() or f.stat().st_size < 5:
        return pd.DataFrame()
    return pd.read_csv(f)


def cases_summary(a):
    """1 dong = 1 case x 1 nhan: p50 o muc tai thap nhat; rps/p95/p99/loi/CPU/SQL o muc cao nhat; cong G2."""
    c = a[a.scenario.str.startswith("case_")] if len(a) else a
    if c is None or c.empty:
        return pd.DataFrame()
    try:
        import cases as reg
        meta = {k: (v["kind"], v["title"]) for k, v in reg.CASES.items()}
    except Exception:
        meta = {}
    rows = []
    for (label, scen, seed), g in c.groupby(["label", "scenario", "seed"]):
        g = g.sort_values("users")
        lo, hi = g.iloc[0], g.iloc[-1]
        cid = scen[5:]
        rows.append({"label": label, "case": cid, "loai": meta.get(cid, ("", ""))[0], "mo_ta": meta.get(cid, ("", ""))[1],
                     "seed": seed, "G2": "✓" if g.g2_ok.all() else "✗ " + " | ".join(x for x in g.g2_why if x),
                     "user_thap": int(lo.users), "p50@thap": lo.p50, "user_cao": int(hi.users),
                     "rps@cao": hi.rps, "p95@cao": hi.p95, "p99@cao": hi.p99, "loi_%@cao": hi.fail_pct,
                     "cpu_ms/req": hi.get("cpu_ms_per_req"), "sql/req": hi.get("sql_per_req"), "bytes/resp": hi.get("avg_bytes")})
    return pd.DataFrame(rows).sort_values(["case", "label"]).round(2)


def abuse_summary(ab, label):
    q = ab[ab.label == label] if len(ab) else ab
    if q.empty:
        return {}
    p, f = int((q.status == "PASS").sum()), int((q.status == "FAIL").sum())
    return {"score_pct": 100 * p / (p + f) if p + f else nan, "fail": f, "info": int((q.status == "INFO").sum()),
            "error": int((q.status == "ERROR").sum()), "n": len(q)}


# ================================================================== bieu do + bao cao
def plot_core(a, save=True):
    """S1: duong cong tai. Diem rong = khong dat G2 (khong duoc doc)."""
    import matplotlib.pyplot as plt
    c = a[(a.scenario == "core") & (a.tag == "") & (a.seed == "small") & (a.instances == 1) & (a.cpus_key == "free")]
    if c.empty:
        print("chua co du lieu core")
        return
    fig, ax = plt.subplots(1, 3, figsize=(15, 4))
    for l, g in c.groupby("label"):
        g = g.sort_values("users")
        for x, col in zip(ax, ["rps", "p95", "cpu_ms_per_req"]):
            if col not in g:
                continue
            line, = x.plot(g.users, g[col], "-", label=l)
            ok, bad = g[g.g2_ok], g[~g.g2_ok]
            x.plot(ok.users, ok[col], "o", color=line.get_color())
            x.plot(bad.users, bad[col], "o", mfc="none", color=line.get_color())
    for x, t, y in zip(ax, ["S1/P1 Throughput", "P2 p95", "R1 CPU moi request"], ["req/s", "ms", "ms CPU"]):
        x.set_title(t)
        x.set_xlabel("so user")
        x.set_ylabel(y)
        x.grid(alpha=.3)
        x.legend(title="o rong = ✗ G2")
    plt.tight_layout()
    if save:
        REPORT.mkdir(parents=True, exist_ok=True)
        fig.savefig(REPORT / "core.png", dpi=130)
    plt.show()


def plot_security(num, save=True):
    import matplotlib.pyplot as plt
    labels = [c for c in num.columns if c not in ("ma", "thuoc_do", "don_vi", "tot_hon", "muc")]
    sec = num[num.ma.str.startswith("SEC") | (num.ma == "I1")]
    sec = sec[sec.don_vi == "%"]
    if sec.empty or not labels:
        return
    sub = sec.set_index(sec.ma + " " + sec.thuoc_do)[labels].astype(float)
    if sub.dropna(how="all").empty:
        return
    fig, ax = plt.subplots(figsize=(8, 0.45 * len(sub) + 1))
    sub.plot.barh(ax=ax)
    ax.set_xlim(0, 105)
    ax.set_xlabel("% dat")
    ax.grid(alpha=.3, axis="x")
    plt.tight_layout()
    if save:
        REPORT.mkdir(parents=True, exist_ok=True)
        fig.savefig(REPORT / "security.png", dpi=130)
    plt.show()


def write_report(a, runs, cmp_, sc_show, cases=None, abuse=None):
    REPORT.mkdir(parents=True, exist_ok=True)
    runs.to_csv(REPORT / "runs.csv", index=False)
    a.to_csv(REPORT / "summary.csv", index=False)
    cmp_.to_csv(REPORT / "compare.csv", index=False)
    sc_show.to_csv(REPORT / "scorecard.csv", index=False)
    if cases is not None and len(cases):
        cases.to_csv(REPORT / "cases.csv", index=False)
    if abuse is not None and len(abuse):
        abuse.drop(columns=["metrics"], errors="ignore").to_csv(REPORT / "abuse.csv", index=False)
    labels = [c for c in sc_show.columns if c not in ("ma", "thuoc_do", "don_vi", "tot_hon", "muc")]
    md = ["# Ket qua benchmark DiagramIO", "",
          "`✗ Gx` = khong dat cong hop le => con so khong duoc doc/so sanh. `—` = chua do.", "",
          "| Ma | Thuoc do | Don vi | Tot hon | Muc | " + " | ".join(labels) + " |",
          "|---|---|---|---|---|" + "---|" * len(labels)]
    for _, r in sc_show.iterrows():
        md.append(f"| {r['ma']} | {r['thuoc_do']} | {r['don_vi']} | {r['tot_hon']} | {r['muc']} | "
                  + " | ".join(str(r[l]).replace("|", "/") for l in labels) + " |")
    (REPORT / "report.md").write_text("\n".join(md))
    return REPORT / "report.md"
