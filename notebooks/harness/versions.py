"""Chọn commit trên nhánh main để đo và so sánh.

  import versions
  versions.show_commits(20)                      # liệt kê 20 commit gần nhất của main (đánh dấu cái đã đo)
  versions.add_version('v2', '1a2b3c4')          # đăng ký nhãn 'v2' = commit đó (phải nằm trên main)
  versions.add_version(ref='1a2b3c4')            # nhãn tự đặt: c_1a2b3c4
  versions.add_version('tip', 'main')            # commit mới nhất của main

Chỉ nhận commit là tổ tiên của origin/main (kể cả commit trong nhánh đã merge vào main).
Kết quả ghi vào config.json (CFG['versions']) và trả về nhãn.
"""
import json
import os
import pathlib
import re
import subprocess

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/bench"))
REPO_URL = "https://github.com/Phamminh161005/DiagramIO.git"
SEP = "\x1f"


def repo():
    return BASE / "work" / "_repo"


def _git(*args, check=True):
    r = subprocess.run(["git", "-C", str(repo()), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:300]}")
    return r.stdout.strip(), r.returncode


def ensure_repo(url=None, fetch=True):
    """Clone nếu chưa có; fetch để thấy commit mới."""
    url = url or _cfg().get("repo_url") or REPO_URL
    if not (repo() / ".git").exists() and not (repo() / "HEAD").exists():
        repo().parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "clone", "-q", url, str(repo())], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("git clone lỗi: " + r.stderr[:300])
    elif fetch:
        _git("fetch", "-q", "--all", "--tags", check=False)
    return repo()


def main_ref():
    """origin/main (hoặc origin/master / nhánh mặc định của remote nếu repo không có main)."""
    for cand in ("origin/main", "origin/master"):
        if _git("rev-parse", "--verify", "-q", cand, check=False)[1] == 0:
            return cand
    out, rc = _git("symbolic-ref", "-q", "refs/remotes/origin/HEAD", check=False)
    if rc == 0 and out:
        return out.replace("refs/remotes/", "")
    for cand in ("main", "master"):
        if _git("rev-parse", "--verify", "-q", cand, check=False)[1] == 0:
            return cand
    raise RuntimeError("Không tìm thấy nhánh main (origin/main hoặc origin/master).")


def _cfg_path():
    return BASE / "config.json"


def _cfg():
    try:
        return json.loads(_cfg_path().read_text())
    except Exception:
        return {}


def commit_info(ref):
    out, _ = _git("show", "-s", f"--format=%H{SEP}%h{SEP}%ad{SEP}%an{SEP}%s", "--date=short", ref + "^{commit}")
    full, short, date, author, subject = out.split(SEP, 4)
    return {"sha": full, "short": short, "date": date, "author": author, "subject": subject}


def list_commits(n=30, search=None, first_parent=False):
    """Commit gần nhất của main. search: lọc theo chữ trong mô tả (không phân biệt hoa thường)."""
    ensure_repo()
    args = ["log", main_ref(), f"--format=%H{SEP}%h{SEP}%ad{SEP}%an{SEP}%s", "--date=short", "-n", str(n if not search else 2000)]
    if first_parent:
        args.append("--first-parent")
    out, _ = _git(*args)
    measured = {}
    for lab, ref in _cfg().get("versions", {}).items():
        try:
            measured[commit_info(ref)["sha"]] = lab
        except Exception:
            pass
    rows = []
    for line in out.splitlines():
        full, short, date, author, subject = line.split(SEP, 4)
        if search and search.lower() not in subject.lower():
            continue
        rows.append({"sha": full, "short": short, "date": date, "author": author, "subject": subject, "label": measured.get(full, "")})
        if len(rows) >= n:
            break
    return rows


def show_commits(n=20, search=None, first_parent=False):
    rows = list_commits(n, search, first_parent)
    print(f"Nhánh {main_ref()} — {len(rows)} commit (cột 'nhãn' = đã đăng ký để đo):")
    print(f"{'#':>3}  {'commit':<8} {'ngày':<10} {'nhãn':<14} mô tả")
    for i, r in enumerate(rows, 1):
        print(f"{i:>3}  {r['short']:<8} {r['date']:<10} {r['label']:<14} {r['subject'][:80]}")
    return rows


def resolve(ref):
    """Đổi ref (sha ngắn/dài, tag, 'main', 'HEAD~3'...) thành commit và kiểm tra nằm trên main."""
    ensure_repo()
    if not re.match(r"^[\w./~^@-]+$", ref):
        raise ValueError(f"ref không hợp lệ: {ref!r}")
    out, rc = _git("rev-parse", "--verify", "-q", ref + "^{commit}", check=False)
    if rc != 0:
        raise ValueError(f"Không tìm thấy commit '{ref}' trong repo (đã fetch chưa? gõ đúng sha chưa?)")
    if _git("merge-base", "--is-ancestor", out, main_ref(), check=False)[1] != 0:
        raise ValueError(f"Commit {out[:7]} KHÔNG nằm trên {main_ref()}. Chỉ so sánh các commit đã vào main.")
    return commit_info(out)


def add_version(label=None, ref=None, cfg=None):
    """Đăng ký phiên bản. Trả về nhãn. Truyền cfg (dict CFG của notebook) để cập nhật luôn bản trong bộ nhớ."""
    if ref is None and label is not None and re.match(r"^[0-9a-f]{6,40}$", label):
        label, ref = None, label            # add_version('1a2b3c4') = chỉ truyền commit
    if ref is None:
        raise ValueError("Cần ref (commit/tag/nhánh), ví dụ add_version('v2', '1a2b3c4')")
    info = resolve(ref)
    label = label or f"c_{info['short']}"
    if not re.match(r"^[A-Za-z0-9_.-]+$", label):
        raise ValueError("Nhãn chỉ gồm chữ, số, _ . -")
    c = _cfg()
    old = c.setdefault("versions", {}).get(label)
    if old and commit_info(old)["sha"] != info["sha"]:
        raise ValueError(f"Nhãn '{label}' đang trỏ tới {old}; chọn nhãn khác hoặc xóa kết quả cũ trước (kẻo trộn số đo của 2 commit).")
    c["versions"][label] = info["short"]
    _cfg_path().write_text(json.dumps(c, indent=1))
    if cfg is not None:
        cfg.setdefault("versions", {})[label] = info["short"]
    print(f"✓ nhãn '{label}' = {info['short']} ({info['date']}) {info['subject']}")
    return label
