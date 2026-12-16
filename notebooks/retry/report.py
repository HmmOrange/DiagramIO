"""Nap ket qua (results/results.jsonl), bang + bieu do + tong ket cong cho notebook retry/idempotency."""
import json
import os
import pathlib

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/retry"))
OUT = BASE / "results" / "figures"
C = {"none": "#6b7280", "immediate": "#c2410c", "expo": "#0b8f7a", "hammer": "#c2410c", "honor": "#0b8f7a",
     "ok": "#0b8f7a", "bad": "#c2410c", "info": "#2563eb", "naive": "#c2410c", "safe": "#0b8f7a"}
LABEL = {"none": "không retry", "immediate": "retry ngay (GET lại + PUT)", "expo": "backoff mũ + full jitter",
         "hammer": "dập liên tục", "honor": "theo Retry-After", "naive": "thử lại mù", "safe": "cách an toàn"}
plt.rcParams.update({"figure.dpi": 110, "axes.grid": True, "grid.alpha": .25, "axes.spines.top": False,
                     "axes.spines.right": False, "font.size": 9})


def load(stamp=None):
    f = BASE / "results" / "results.jsonl"
    recs = [json.loads(l) for l in f.read_text().splitlines() if l.strip()] if f.exists() else []
    if stamp:
        recs = [r for r in recs if r["stamp"] == stamp]
    return recs


def rows(recs, test, kind="row"):
    return pd.DataFrame([r["data"] for r in recs if r["test"] == test and r["kind"] == kind])


def series(recs, test):
    return [r["data"] for r in recs if r["test"] == test and r["kind"] == "series"]


def _save(fig, name, title):
    fig.suptitle(title, x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.png", bbox_inches="tight")
    plt.show()


# ------------------------------------------------------------------ cong
def gates(recs):
    """Bang cac cong theo test: PASS/FAIL (gate) hoac INFO (quan sat hanh vi that, khong gate)."""
    ch = [dict(test=r["test"], **r["data"]) for r in recs if r["kind"] == "check"]
    df = pd.DataFrame(ch)
    if df.empty:
        return df
    df["kết quả"] = np.where(df["gate"], np.where(df["ok"], "PASS", "FAIL"), np.where(df["ok"], "quan sát", "quan sát"))
    return df[["test", "kết quả", "name", "detail"]].rename(columns={"name": "kiểm tra", "detail": "chi tiết"})


def verdict(recs):
    df = gates(recs)
    if df.empty:
        return "chưa có kết quả"
    per = df[df["kết quả"].isin(["PASS", "FAIL"])].groupby("test")["kết quả"].apply(lambda s: "PASS" if (s == "PASS").all() else "FAIL")
    return per


# ------------------------------------------------------------------ T1
def t1_table(recs):
    d = rows(recs, "T1")
    if d.empty:
        return d
    g = d.groupby(["N", "strategy"]).agg(success=("success_rate", "median"), attempts=("attempts_mean", "median"), put_409=("put_409", "median"),
                                          req_per_save=("requests_per_save", "median"), extra=("extra_requests", "median"),
                                          save_p95_ms=("save_p95_ms", "median"), lost=("lost_updates", "sum"), phantom=("phantom_writes", "sum"),
                                          ver_ok=("version_once_per_2xx", "all"), err_5xx=("http_5xx", "sum")).reset_index()
    g["strategy"] = g["strategy"].map(LABEL)
    g["success"] = (g["success"] * 100).round(1).astype(str) + "%"
    return g.round(2)


def fig_t1(recs):
    d = rows(recs, "T1")
    if d.empty:
        return
    Ns = sorted(d["N"].unique())
    strats = ["none", "immediate", "expo"]
    panels = [("success_rate", "Tỉ lệ lần sửa lưu được", 100), ("save_p95_ms", "p95 thời gian lưu (ms, gồm nghĩ + retry)", 1),
              ("requests_per_save", "Request / lần lưu thành công (khuếch đại)", 1), ("put_409", "Số PUT bị 409 (lãng phí)", 1)]
    fig, axs = plt.subplots(1, 4, figsize=(17, 3.6))
    w = .26
    for ax, (k, t, mul) in zip(axs, panels):
        for i, s in enumerate(strats):
            m = [d[(d["N"] == n) & (d["strategy"] == s)][k].median() * mul for n in Ns]
            ax.bar(np.arange(len(Ns)) + (i - 1) * w, m, w, color=C[s], label=LABEL[s])
        ax.set_xticks(range(len(Ns)), [f"N={n}" for n in Ns])
        ax.set_title(t, fontsize=9)
    axs[0].set_ylim(0, 105)
    axs[0].legend(frameon=False, fontsize=7, loc="lower left")
    _save(fig, "t1_retry_409", "T1 — PUT 409 trên diagram nóng: so sánh chiến lược retry (trung vị các lần lặp)")


# ------------------------------------------------------------------ T2
def fig_t2(recs):
    d = rows(recs, "T2")
    if d.empty:
        return
    d = d.dropna(subset=["obs_n", "exp_n"]).copy()
    d["obs"], d["exp"] = d["obs_n"].astype(float), d["exp_n"].astype(float)
    d = d[d["scenario"].str.match(r"^[ABCD]\d?")]
    fig, ax = plt.subplots(figsize=(10, 0.55 * len(d) + 1.4))
    y = np.arange(len(d))
    ax.barh(y + .18, d["exp"], .34, color="#9ca3af", label="lý tưởng (idempotent)")
    ax.barh(y - .18, d["obs"], .34, color=[C["bad"] if o > e else C["ok"] for o, e in zip(d["obs"], d["exp"])], label="quan sát được")
    ax.set_yticks(y, [f"{s[:60]}  [{r[:28]}]" for s, r in zip(d["scenario"], d["retry"])], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("Số snapshot / backup tạo ra cho MỘT thao tác logic (đỏ = trùng lặp)")
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    _save(fig, "t2_idempotency", "T2 — POST /versions và restore khi client thử lại sau mất response")


# ------------------------------------------------------------------ T3
def fig_t3(recs):
    s = series(recs, "T3")
    if not s:
        return
    s = s[-1]
    ev = pd.DataFrame(s["ev"], columns=["t", "role", "ok", "status", "retries"])
    ev["sec"] = ev["t"].astype(int)
    fig, axs = plt.subplots(1, 2, figsize=(15, 3.8), gridspec_kw={"width_ratios": [2, 1]})
    ax = axs[0]
    for role, col, ls in (("GET", C["safe"], "-"), ("PUT-safe", C["info"], "-"), ("PUT-naive", C["naive"], "--"), ("POST-naive", "#7c3aed", "--")):
        e = ev[(ev["role"] == role) & (~ev["ok"])]
        n = e.groupby("sec").size().reindex(range(int(ev["sec"].max()) + 1), fill_value=0)
        ax.plot(n.index, n.values, color=col, ls=ls, lw=1.8, label=f"{role}: lỗi client thấy")
    for t, name in s["events"]:
        ax.axvline(t, color="#111", lw=.8, ls=":")
        ax.text(t, ax.get_ylim()[1] * .98, " " + name[:24], rotation=90, va="top", fontsize=7)
    ax.set_xlabel("giây")
    ax.set_ylabel("Lỗi nhìn thấy / giây")
    ax.legend(frameon=False, fontsize=7)
    ax.set_title("Lỗi client nhìn thấy theo thời gian (đường chấm = sự cố)", fontsize=9)
    t = rows(recs, "T3").set_index("op")
    ax = axs[1]
    labs = [i for i in t.index]
    ax.barh(range(len(labs)), t["client_failures"].fillna(0), color=C["bad"], label="lỗi client thấy")
    ax.barh(range(len(labs)), t["retried"].fillna(0), left=t["client_failures"].fillna(0), color="#f59e0b", alpha=.6, label="phải thử lại")
    ax.set_yticks(range(len(labs)), labs, fontsize=8)
    ax.invert_yaxis()
    ax.legend(frameon=False, fontsize=7)
    ax.set_title("Theo loại thao tác", fontsize=9)
    _save(fig, "t3_rolling", "T3 — kill replica + rolling update sau Nginx")


# ------------------------------------------------------------------ T4
def fig_t4(recs):
    d = rows(recs, "T4")
    if d.empty:
        return
    d = d[d["status"].apply(lambda x: isinstance(x, (int, float)))].copy()
    fig, ax = plt.subplots(figsize=(11, 0.45 * len(d) + 1.2))
    cols = [C["ok"] if o else C["bad"] for o in d["ok"]]
    ax.barh(range(len(d)), d["status"], color=cols)
    for i, (st, ex) in enumerate(zip(d["status"], d["expect"])):
        ax.text(st + 5, i, f"{int(st)}  (kỳ vọng {ex})", va="center", fontsize=8)
    ax.set_yticks(range(len(d)), [s[:70] for s in d["step"]], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 700)
    ax.set_xlabel("HTTP status của từng bước")
    _save(fig, "t4_refresh", "T4 — refresh token: thử lại sau mất response và cách làm đúng")


# ------------------------------------------------------------------ T5
def t5_table(recs):
    d = rows(recs, "T5")
    return d.drop(columns=[c for c in ("series",) if c in d]) if not d.empty else d


def fig_t5(recs):
    sr = series(recs, "T5")
    if not sr:
        return
    fig, axs = plt.subplots(1, 3, figsize=(16, 3.6))
    for ax, part, title in ((axs[0], "429", "429: request tích lũy (đến khi hồi phục)"), (axs[1], "503", "503: request tích lũy (16 client)")):
        for s in [x for x in sr if x["part"] == part]:
            ev = np.array([e[0] for e in s["ev"]])
            ev.sort()
            ax.step(ev, np.arange(1, len(ev) + 1), color=C[s["strategy"]], lw=2, label=LABEL[s["strategy"]])
            ok = [e[0] for e in s["ev"] if e[1] == 200]
            if ok:
                ax.axvline(min(ok) if part == "429" else max(ok), color=C[s["strategy"]], ls=":", lw=1)
        ax.set_yscale("log")
        ax.set_xlabel("giây")
        ax.set_title(title, fontsize=9)
        ax.legend(frameon=False, fontsize=7)
    d = rows(recs, "T5")
    b = d[d["part"] == "503 bulkhead"]
    ax = axs[2]
    x = np.arange(len(b))
    ax.bar(x - .2, b["r503"], .4, color="#f59e0b", label="503")
    ax.bar(x + .2, b["r429"], .4, color=C["bad"], label="429 (do dập làm cạn principal)")
    ax.set_xticks(x, [LABEL[s] for s in b["strategy"]])
    for i, r in enumerate(b["recovery_max_s"]):
        ax.text(i, 0, f"hồi phục tối đa {r:.1f}s" if r == r and r is not None else "không hồi phục", ha="center", va="bottom", fontsize=8)
    ax.set_title("Bulkhead BCrypt: phản hồi bị từ chối", fontsize=9)
    ax.legend(frameon=False, fontsize=7)
    _save(fig, "t5_retry_after", "T5 — 429 / 503 và Retry-After: dập liên tục vs tuân theo")
