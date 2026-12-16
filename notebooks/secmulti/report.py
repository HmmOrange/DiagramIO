"""Tong hop ket qua secmulti: bang theo mode va cong (gate). Khong goi Docker, chi doc lib.RESULTS."""
import pandas as pd

import lib


def table():
    df = pd.DataFrame(lib.RESULTS)
    if df.empty:
        return df
    g = df.groupby(["mode", "test"])["ok"].agg(pass_="sum", total="count").reset_index()
    g["fail"] = g["total"] - g["pass_"]
    return g


def summary(modes=None):
    """Mot dong / mode: so check dat / tong, ro ri, 5xx bat thuong, ket luan."""
    df = pd.DataFrame(lib.RESULTS)
    bad = pd.DataFrame(lib.BAD5XX)
    rows = []
    for m in (modes or sorted(df["mode"].unique(), key=lambda x: lib.MODES.index(x) if x in lib.MODES else 99)):
        if m in ("-",):
            continue
        d = df[df["mode"] == m]
        leaks = d[(~d["ok"]) & d["id"].str.match(r"^(AZ|RD|RV)")]
        b = bad[bad["mode"] == m] if not bad.empty else bad
        rows.append({"mode": m, "checks": len(d), "pass": int(d["ok"].sum()), "fail": int((~d["ok"]).sum()),
                     "leak_checks_failed": len(leaks), "unexpected_5xx": len(b),
                     "gate": "PASS" if d["ok"].all() and len(b) == 0 else "FAIL"})
    return pd.DataFrame(rows)


def failures():
    df = pd.DataFrame(lib.RESULTS)
    return df[~df["ok"]][["mode", "id", "name", "detail"]] if not df.empty else df


def gate():
    s = summary()
    return bool((s["gate"] == "PASS").all()) if not s.empty else False
