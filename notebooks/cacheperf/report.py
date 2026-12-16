"""Nap ket qua + ve bieu do + cong dat/truot cho notebook diagramio-cache.ipynb."""
import json
import os
import pathlib

import matplotlib
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/cacheperf"))
MODES = ["off", "caffeine", "redis", "tiered"]
COLORS = {"off": "#6b7280", "caffeine": "#0072b2", "redis": "#d55e00", "tiered": "#009e73"}   # Okabe-Ito
MARKERS = {"off": "o", "caffeine": "s", "redis": "^", "tiered": "D"}
KIND_TITLE = {"Z": "Z: Zipf (s=1)", "U": "U: đều", "W": "W: Zipf + 10% PUT"}
plt.rcParams.update({"figure.dpi": 110, "axes.grid": True, "grid.alpha": .25, "axes.spines.top": False,
                     "axes.spines.right": False, "font.size": 9})
OUT = BASE / "results" / "figures"


def _save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.png", bbox_inches="tight")
    plt.show()


# ============================================================ hieu nang
def load(stamp=None):
    f = BASE / "results" / "cache" / "measures.jsonl"
    rows = []
    if not f.exists():
        return pd.DataFrame()
    for line in f.read_text().splitlines():
        m = json.loads(line)
        if stamp is not None and m.get("stamp") != stamp:
            continue
        g, p = m["labels"].get("get", {}), m["labels"].get("put", {})
        rows.append({
            "mode": m["mode"], "ninst": m["ninst"], "kind": m["kind"], "rep": m["rep"], "n": m["n"], "rps": m["rps"],
            "p50": g.get("p50"), "p95": g.get("p95"), "p99": g.get("p99"), "kb_resp": (g.get("bytes") or 0) / 1024,
            "errors": sum(v["errors"] for v in m["labels"].values()), "s5xx": sum(v["s5xx"] for v in m["labels"].values()),
            "put_n": p.get("n", 0), "put_conflicts": p.get("conflicts", 0),
            "hit_ratio": m.get("hit_ratio"), "asks": m.get("asks"), "local_hits": m.get("local_hits"), "redis_hits": m.get("redis_hits"),
            "redis_errors": m.get("redis_errors"), "redis_bypass": m.get("redis_bypass"),
            "db_ms_per_req": m.get("db_ms_per_req"), "db_calls_per_req": m.get("db_calls_per_req"),
            "cpu_ms_per_req": m.get("cpu_ms_per_req"), "redis_cpu_ms_per_req": m.get("redis_cpu_ms_per_req"),
            "redis_used_mb": m.get("redis_used_mb"), "rss_mb": m.get("rss_mb"),
            "client_bound": m.get("client_bound"), "client_cpu": m.get("client_cpu")})
    return pd.DataFrame(rows)


def validity(df):
    """Cong hop le: co 5xx / loi ket noi, hoac may do (Python) bao hoa => khong tin so do."""
    bad = df[(df["s5xx"] > 0)]
    cb = df[df["client_bound"] == True]
    print(f"Tổng phép đo: {len(df)} | có 5xx hoặc lỗi kết nối: {len(bad)} | máy đo (Python) bão hòa: {len(cb)}")
    if len(bad):
        print(bad[["mode", "ninst", "kind", "rep", "n", "s5xx"]].to_string(index=False))
    if len(cb):
        print("— Máy đo bão hòa (rps của cấu hình nhanh bị đánh giá thấp):")
        print(cb[["mode", "ninst", "kind", "rep", "client_cpu"]].to_string(index=False))
    return {"s5xx": int(df["s5xx"].sum()), "client_bound": int(len(cb))}


def _bars(ax, sub, y, kinds, modes, fmt="{:.0f}", ylabel=None):
    w = 0.8 / len(modes)
    for j, mode in enumerate(modes):
        xs, med, lo, hi = [], [], [], []
        for i, k in enumerate(kinds):
            s = sub[(sub["mode"] == mode) & (sub["kind"] == k)][y].dropna()
            if s.empty:
                continue
            xs.append(i + (j - (len(modes) - 1) / 2) * w)
            med.append(s.median())
            lo.append(s.median() - s.min())
            hi.append(s.max() - s.median())
        if xs:
            ax.bar(xs, med, w * 0.92, color=COLORS[mode], label=mode, yerr=[lo, hi], capsize=2, error_kw={"lw": 0.8})
            for x, v in zip(xs, med):
                ax.text(x, v, fmt.format(v), ha="center", va="bottom", fontsize=6.5)
    ax.set_xticks(range(len(kinds)))
    ax.set_xticklabels([KIND_TITLE[k] for k in kinds])
    if ylabel:
        ax.set_ylabel(ylabel)
    ax.set_ylim(bottom=0)


def fig_perf(df, ninsts, kinds=("Z", "U", "W")):
    rows = [("rps", "Thông lượng (req/s)", "{:.0f}"), ("p95", "p95 của GET (ms)", "{:.0f}"), ("hit_ratio", "Hit ratio", "{:.2f}")]
    fig, axs = plt.subplots(len(rows), len(ninsts), figsize=(5.6 * len(ninsts), 2.9 * len(rows)), squeeze=False)
    for j, n in enumerate(ninsts):
        sub = df[df["ninst"] == n]
        for i, (y, yl, fm) in enumerate(rows):
            _bars(axs[i][j], sub, y, [k for k in kinds if k in set(sub["kind"])], [m for m in MODES if m in set(sub["mode"])], fm,
                  yl if j == 0 else None)
            if i == 0:
                axs[i][j].set_title(f"{n} instance" + (" (client round-robin)" if n > 1 else ""), fontsize=10, fontweight="bold")
    h, l = axs[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper right", ncol=4, frameon=False)
    fig.suptitle("Cache sơ đồ: rps, p95 GET, hit ratio (sai số = min–max các lượt)", x=0.01, ha="left",
                 fontsize=11, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    _save(fig, "c1_perf")


def fig_cost(df, ninsts, kinds=("Z", "U", "W")):
    rows = [("db_ms_per_req", "SQL ms / request (PostgreSQL)", "{:.2f}"), ("cpu_ms_per_req", "CPU app ms / request (tổng các instance)", "{:.2f}")]
    fig, axs = plt.subplots(len(rows), len(ninsts), figsize=(5.6 * len(ninsts), 2.9 * len(rows)), squeeze=False)
    for j, n in enumerate(ninsts):
        sub = df[df["ninst"] == n]
        for i, (y, yl, fm) in enumerate(rows):
            _bars(axs[i][j], sub, y, [k for k in kinds if k in set(sub["kind"])], [m for m in MODES if m in set(sub["mode"])], fm,
                  yl if j == 0 else None)
            if i == 0:
                axs[i][j].set_title(f"{n} instance", fontsize=10, fontweight="bold")
    h, l = axs[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper right", ncol=4, frameon=False)
    fig.suptitle("Chi phí mỗi request: SQL của PostgreSQL và CPU của app", x=0.01, ha="left",
                 fontsize=11, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    _save(fig, "c2_cost")


def summary(df):
    """Bang tong ket: trung vi cac lan lap, % so voi mode=off cung (ninst, kich ban)."""
    g = df.groupby(["ninst", "kind", "mode"])[["rps", "p50", "p95", "hit_ratio", "db_ms_per_req", "cpu_ms_per_req", "redis_cpu_ms_per_req",
                                              "kb_resp", "put_conflicts", "put_n"]].median().reset_index()
    rows = []
    for (n, k), s in g.groupby(["ninst", "kind"]):
        off = s[s["mode"] == "off"]
        for _, r in s.iterrows():
            o = off.iloc[0] if len(off) else None
            pc = lambda a, b: None if o is None or not b else (a - b) / b * 100
            rows.append({"instance": n, "kịch bản": k, "chế độ": r["mode"], "rps": r["rps"],
                         "rps vs off %": pc(r["rps"], o["rps"]) if o is not None else None,
                         "p50 (ms)": r["p50"], "p95 (ms)": r["p95"], "p95 vs off %": pc(r["p95"], o["p95"]) if o is not None else None,
                         "hit ratio": r["hit_ratio"], "SQL ms/req": r["db_ms_per_req"],
                         "SQL vs off %": pc(r["db_ms_per_req"], o["db_ms_per_req"]) if o is not None else None,
                         "CPU app ms/req": r["cpu_ms_per_req"], "CPU Redis ms/req": r["redis_cpu_ms_per_req"]})
    t = pd.DataFrame(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    t.to_csv(OUT.parent / "summary_perf.csv", index=False)
    return t


# ============================================================ dung dung + bao mat
def authz_table(rows):
    df = pd.DataFrame(rows)
    return df


def authz_gate(name, by_mode):
    """by_mode: {mode: rows}. Truot neu co ca nao sai ma/ sai trang thai hoac ro du lieu."""
    allrows = [r for rows in by_mode.values() for r in rows]
    df = pd.DataFrame(allrows)
    if df.empty:
        print(f"{name}: chưa có kết quả")
        return None
    pivot = df.pivot_table(index="case", columns="mode", values="pass", aggfunc="all", sort=False)
    pivot = pivot.replace({True: "đạt", False: "TRƯỢT"})
    bad = df[~df["pass"]]
    leak = df[df["leak"]]
    print(f"{name}: {len(df)} lượt kiểm | trượt: {len(bad)} | rò dữ liệu: {len(leak)}")
    if len(bad):
        print(bad[["mode", "case", "expect", "got", "leak", "detail"]].to_string(index=False))
    return pivot, {"fail": int(len(bad)), "leak": int(len(leak)), "total": int(len(df))}


# ============================================================ chiu loi
def to_df(res):
    d = pd.DataFrame(res["recs"], columns=["t", "status", "ms", "first_bad", "retried"])
    d["sec"] = d["t"].astype(int)
    return d


def analyze(res, off_p95=None, timeout_ms=500, bypass_s=5):
    """Tom tat mot lan chay: so loi (co / khong retry), p95 truoc / trong / sau su co, do tre toi da, thoi gian hoi phuc."""
    d = to_df(res)
    tf, th, tot = res["t_fault"], res["t_heal"], res["total"]
    ok = d[d["status"] == 200]
    pre = ok[ok["t"] < tf]
    # trong su co: bo cua so bypass (5 s dau) de do trang thai on dinh; cua so dau tinh rieng
    first = ok[(ok["t"] >= tf) & (ok["t"] < tf + bypass_s + 1)]
    steady = ok[(ok["t"] >= tf + bypass_s + 1) & (ok["t"] < th)]
    post = ok[ok["t"] >= th]
    q = lambda s, p: float(np.percentile(s["ms"], p)) if len(s) else None
    base = q(pre, 95)
    # thoi gian hoi phuc: sau khi heal, giay dau tien ma p95 theo giay <= 1.5*baseline va giu duoc 3 giay lien tiep
    per = ok.groupby("sec")["ms"].quantile(.95)
    thr = 1.5 * (base or 0) + 10
    rec_s = None
    secs = [s for s in per.index if s >= int(th)]
    for i, s in enumerate(secs):
        if all(per.get(s2, 1e9) <= thr for s2 in secs[i:i + 3]):
            rec_s = s - th
            break
    out = {
        "mode": res["mode"], "fault": res["fault"], "retry": res["retry"], "timeout": res["timeout"], "requests": len(d),
        "5xx/lỗi lần 1": int(d["first_bad"].sum()), "lỗi sau retry": int(((d["status"] != 200)).sum()),
        "retry đã dùng": int(d["retried"].sum()),
        "p95 trước (ms)": base, "p95 cửa sổ đầu (ms)": q(first, 95), "p95 trong sự cố ổn định (ms)": q(steady, 95),
        "max trong sự cố (ms)": float(d[(d["t"] >= tf) & (d["t"] < th)]["ms"].max()) if len(d) else None,
        "p95 sau hồi phục (ms)": q(post[post["t"] >= th + 10], 95), "hồi phục sau (s)": rec_s,
        "hit Redis sau hồi phục": res["counters_post"].get("redis_hits"),
        "hit local sau hồi phục": res["counters_post"].get("local_hits"), "redis bypass": res["counters"].get("redis_bypass"),
        "redis lỗi": res["counters"].get("redis_errors"), "off p95 (ms)": off_p95,
    }
    return out


def resil_gates(a, timeout_ms=500):
    """Cong cho mot lan chay: (ten, dat?). Nguong la heuristic, ghi ro trong notebook."""
    g = []
    g.append(("không có 5xx / lỗi kết nối ở lần gọi đầu (không cần retry)", a["5xx/lỗi lần 1"] == 0))
    g.append(("không còn lỗi sau retry", a["lỗi sau retry"] == 0))
    if a["fault"] == "stop":
        lim = max(2 * (a["off p95 (ms)"] or 0), (a["off p95 (ms)"] or 0) + 50)
        if a["p95 trong sự cố ổn định (ms)"] is not None:
            g.append((f"p95 trong sự cố (sau cửa sổ bypass) ≤ max(2×p95 off, +50ms) = {lim:.0f} ms", a["p95 trong sự cố ổn định (ms)"] <= lim))
        g.append(("hồi phục (p95 về mức trước sự cố) trong 15 s sau khi bật lại", a["hồi phục sau (s)"] is not None and a["hồi phục sau (s)"] <= 15))
        g.append(("Redis được dùng lại sau khi bật lại (có lượt hit Redis sau khi bật lại)", (a["hit Redis sau hồi phục"] or 0) > 0))
    if a["fault"] == "pause":
        g.append((f"độ trễ tối đa < timeout + 1500 ms = {timeout_ms + 1500} ms", (a["max trong sự cố (ms)"] or 0) < timeout_ms + 1500))
        g.append(("Redis được dùng lại sau unpause (có lượt hit)", (a["hit Redis sau hồi phục"] or 0) > 0))
    return g


def fig_resilience(results, off_res=None, title="Độ trễ GET theo thời gian khi Redis gặp sự cố"):
    """results: list res (moi cai mot o). Doc theo giay: p50, p95, max; vung to = Redis hong."""
    n = len(results)
    fig, axs = plt.subplots(1, n, figsize=(5.4 * n, 3.4), squeeze=False)
    for ax, res in zip(axs[0], results):
        d = to_df(res)
        d = d[d["sec"] < int(res["total"])]       # bo giay cuoi (do dang dang)
        ok = d[d["status"] == 200]
        g = ok.groupby("sec")["ms"]
        c = COLORS.get(res["mode"], "k")
        ax.plot(g.quantile(.5).index, g.quantile(.5), color=c, lw=1.6, label="p50")
        ax.plot(g.quantile(.95).index, g.quantile(.95), color=c, lw=1.2, ls="--", label="p95")
        ax.plot(g.max().index, g.max(), color="#888", lw=.7, alpha=.8, label="max")
        err = d[d["status"] != 200].groupby("sec").size()
        if len(err):
            ax.scatter(err.index, [ax.get_ylim()[1] * .95] * len(err), marker="x", color="red", label="lỗi (sau retry)", zorder=5)
        ax.axvspan(res["t_fault"], res["t_heal"], color="#d55e00", alpha=.10, label="Redis hỏng")
        ax.set_yscale("log")
        ax.set_xlabel("giây")
        ax.set_title(f"{res['mode']} · {res['fault']} · timeout {res['timeout']}", fontsize=9)
    axs[0][0].set_ylabel("độ trễ GET (ms, log)")
    h, l = axs[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper right", ncol=5, frameon=False, fontsize=8)
    fig.suptitle(title, x=0.01, ha="left", fontsize=11, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    _save(fig, "c4_resilience_" + "_".join(sorted({f"{r['mode']}-{r['fault']}" for r in results})))
