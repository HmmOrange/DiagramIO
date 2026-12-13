"""Ghi cấu hình của mỗi lượt đo ablation theo ADR-016. Chỉ dùng thư viện chuẩn, copy vào notebook nào cũng được.

Luồng dùng trong notebook:

    import bench_meta as bm
    flags = {"etag.enabled": True}                     # cấu hình muốn đo, so với C0 (tất cả tắt)
    env = bm.env_for(flags)                            # {"APP_FEATURES_ETAG_ENABLED": "true"} -> truyền cho app
    ... khởi động app với env, đợi sẵn sàng ...
    actual = bm.flags_from_log(app_log_text)           # đọc lại dòng "Feature flags (app.features): {...}"
    bm.check_flags(flags, actual)                      # lệch thì dừng, không đo nhầm cấu hình
    meta = bm.run_meta("C0+etag", actual, repo=".")    # commit, máy, cờ thật
    bm.save_run_meta("results/C0+etag", meta)          # results/C0+etag/meta.json cạnh kết quả đo

Sau khi notebook chạy xong (file .ipynb đã lưu), gộp các meta.json vào metadata của notebook:

    python notebooks/tools/bench_meta.py stamp <notebook.ipynb> results/*/meta.json

Lệnh khác:
    python notebooks/tools/bench_meta.py env etag.enabled=true cache.mode=caffeine   # in dòng KEY=value cho .env
    python notebooks/tools/bench_meta.py --selftest
"""
import json
import os
import pathlib
import platform
import re
import subprocess
import sys

LOG_PREFIX = "Feature flags (app.features): "
_LOG_RE = re.compile(re.escape(LOG_PREFIX) + r"(\{.*\})\s*$")
# Giá trị coi là "tắt" khi so cờ mong muốn với cờ app báo; cờ không xuất hiện trong log = mặc định = tắt
_OFF_VALUES = {"false", "off", "none", "disabled", "0", ""}
# Các cờ mặc định bật trong application.yml (ADR-026). Notebook pha 2 đo trên nền này nên không cần lặp lại;
# notebook đo ablation từ upstream dùng UPSTREAM_FLAGS để tắt cả ba cờ.
DEFAULT_ON_FLAGS = {
    "readmodel.access": True,
    "readmodel.list": True,
    "readmodel.versions": True,
}
UPSTREAM_FLAGS = {flag: False for flag in DEFAULT_ON_FLAGS}


def env_var(flag):
    """Tên biến môi trường Spring nhận cho cờ: 'data.snapshot-db-copy' -> 'APP_FEATURES_DATA_SNAPSHOTDBCOPY'.

    Spring bỏ dấu '-' và đổi '.' thành '_' khi ánh xạ biến môi trường (relaxed binding).
    """
    return "APP_FEATURES_" + flag.replace("-", "").replace(".", "_").upper()


def _text(value):
    return str(value).lower() if isinstance(value, bool) else str(value)


def env_for(flags):
    """Biến môi trường để bật cấu hình `flags` ({'etag.enabled': True, 'cache.mode': 'caffeine'})."""
    return {env_var(flag): _text(value) for flag, value in flags.items()}


def flags_from_log(log_text):
    """Cờ app báo ở dòng log gần nhất (lần khởi động cuối). Không thấy dòng nào thì báo lỗi."""
    found = None
    for line in log_text.splitlines():
        match = _LOG_RE.search(line)
        if match:
            found = match.group(1)
    if found is None:
        raise ValueError(f"không thấy dòng '{LOG_PREFIX}...' trong log; app chưa sẵn sàng hoặc thiếu FeatureFlagsReporter")
    return json.loads(found)


def _normalize(value):
    text = _text(value).strip().lower()
    return "off" if text in _OFF_VALUES else text


def check_flags(expected, actual, *, defaults=DEFAULT_ON_FLAGS):
    """Dừng nếu cờ app báo khác cờ muốn đo (gộp `defaults` rồi ghi đè bằng `expected`).

    Cờ không có trong cả `defaults` lẫn `expected` phải đang tắt trong `actual`.
    """
    merged = {flag.replace("-", ""): (flag, value) for flag, value in (defaults or {}).items()}
    for flag, value in expected.items():
        merged[flag.replace("-", "")] = (flag, value)
    actual_keys = {flag.replace("-", ""): flag for flag in actual}
    problems = []
    for key in sorted(set(merged) | set(actual_keys)):
        want = _normalize(merged[key][1]) if key in merged else "off"
        got = _normalize(actual[actual_keys[key]]) if key in actual_keys else "off"
        if want != got:
            name = merged[key][0] if key in merged else actual_keys[key]
            problems.append(f"{name}: muốn {want}, app đang {got}")
    if problems:
        raise AssertionError("cấu hình app khác cấu hình muốn đo: " + "; ".join(problems))


def _git(repo, *args):
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run_meta(config, flags, repo=".", **extra):
    """Metadata của một lượt đo: tên cấu hình, cờ thật, commit, trạng thái working tree, máy chạy."""
    return {
        "config": config,
        "flags": dict(sorted(flags.items())),
        "commit": _git(repo, "rev-parse", "--short", "HEAD"),
        "dirty": bool(_git(repo, "status", "--porcelain", "--untracked-files=no")),
        "machine": {"platform": platform.platform(), "python": platform.python_version(),
                    "cpus": os.cpu_count()},
        **extra,
    }


def save_run_meta(result_dir, meta):
    path = pathlib.Path(result_dir) / "meta.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def stamp_notebook(notebook, meta_files):
    """Ghi các lượt đo vào notebook.metadata.diagramio.runs (thay lượt cùng tên cấu hình)."""
    notebook = pathlib.Path(notebook)
    data = json.loads(notebook.read_text(encoding="utf-8"))
    section = data.setdefault("metadata", {}).setdefault("diagramio", {})
    runs = {run["config"]: run for run in section.get("runs", [])}
    for meta_file in meta_files:
        meta = json.loads(pathlib.Path(meta_file).read_text(encoding="utf-8"))
        runs[meta["config"]] = meta
    section["adr"] = "ADR-016"
    section["runs"] = [runs[name] for name in sorted(runs)]
    notebook.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return section


def _selftest():
    import tempfile

    assert env_var("etag.enabled") == "APP_FEATURES_ETAG_ENABLED"
    assert env_var("data.snapshot-db-copy") == "APP_FEATURES_DATA_SNAPSHOTDBCOPY"
    assert env_for({"etag.enabled": True, "cache.mode": "caffeine"}) == {
        "APP_FEATURES_ETAG_ENABLED": "true", "APP_FEATURES_CACHE_MODE": "caffeine"}

    log = ("2026-12-13T17:00:00  INFO 1 --- [main] c.d.config.FeatureFlagsReporter : "
           'Feature flags (app.features): {"etag.enabled":"false"}\n'
           "... restart ...\n"
           "2026-12-13T17:05:00  INFO 2 --- [main] c.d.config.FeatureFlagsReporter : "
           'Feature flags (app.features): {"data.snapshot-db-copy":"true","etag.enabled":"true"}\n')
    actual = flags_from_log(log)
    assert actual == {"data.snapshot-db-copy": "true", "etag.enabled": "true"}, actual
    try:
        flags_from_log("no flags here")
        raise AssertionError("phải báo lỗi khi thiếu dòng log")
    except ValueError:
        pass

    check_flags({"etag.enabled": True, "data.snapshotdbcopy": True}, actual, defaults={})
    check_flags({}, {}, defaults={})                      # không có cờ mặc định bật
    check_flags({"cache.mode": "off"}, {}, defaults={})   # tắt tường minh = không đặt
    check_flags({}, {"etag.enabled": "false"}, defaults={})

    # Mốc pha 2 (mặc định readmodel.* = true) và mốc upstream (UPSTREAM_FLAGS)
    phase2_actual = {flag: "true" for flag in DEFAULT_ON_FLAGS}
    check_flags({}, phase2_actual)
    check_flags({"etag.enabled": True}, {**phase2_actual, "etag.enabled": "true"})
    check_flags(UPSTREAM_FLAGS, {flag: "false" for flag in DEFAULT_ON_FLAGS})
    check_flags({**UPSTREAM_FLAGS, "readmodel.access": True},
                {"readmodel.access": "true", "readmodel.list": "false", "readmodel.versions": "false"})

    for expected, got, defs in (
            ({"etag.enabled": True}, phase2_actual, DEFAULT_ON_FLAGS),         # quên truyền env vào container
            ({}, {**phase2_actual, "etag.enabled": "true"}, DEFAULT_ON_FLAGS), # còn sót cờ pha 2 từ lượt trước
            ({}, {**phase2_actual, "readmodel.list": "false"}, DEFAULT_ON_FLAGS), # vô tình tắt nhầm cờ nền
            ({"cache.mode": "redis"}, {"cache.mode": "caffeine"}, {})):
        try:
            check_flags(expected, got, defaults=defs)
            raise AssertionError(f"phải báo lệch: {expected} vs {got}")
        except AssertionError as error:
            assert "khác cấu hình" in str(error), error

    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        nb = tmp / "demo.ipynb"
        nb.write_text(json.dumps({"cells": [], "metadata": {"kernelspec": {"name": "python3"}},
                                  "nbformat": 4, "nbformat_minor": 5}), encoding="utf-8")
        c0 = save_run_meta(tmp / "C0", run_meta("C0", {}, repo=tmp))
        etag = save_run_meta(tmp / "C0+etag", run_meta("C0+etag", {"etag.enabled": "true"}, repo=tmp, seed=42))
        stamp_notebook(nb, [c0, etag])
        stamp_notebook(nb, [etag])                        # chạy lại không nhân đôi lượt đo
        data = json.loads(nb.read_text(encoding="utf-8"))
        runs = data["metadata"]["diagramio"]["runs"]
        assert [run["config"] for run in runs] == ["C0", "C0+etag"], runs
        assert runs[1]["flags"] == {"etag.enabled": "true"} and runs[1]["seed"] == 42
        assert data["metadata"]["kernelspec"] == {"name": "python3"}

    print("SELFTEST OK")


def main(argv):
    if len(argv) >= 2 and argv[1] == "--selftest":
        _selftest()
        return 0
    if len(argv) >= 2 and argv[1] == "env":
        pairs = dict(arg.split("=", 1) for arg in argv[2:])
        for name, value in env_for(pairs).items():
            print(f"{name}={value}")
        return 0
    if len(argv) >= 4 and argv[1] == "stamp":
        section = stamp_notebook(argv[2], argv[3:])
        print(f"{argv[2]}: {len(section['runs'])} lượt đo trong metadata.diagramio.runs")
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv))
