"""Hop dong API DiagramIO + ham dung payload + tien ich HTTP dung chung.

Moi module khac (contract, cases, locustfile, seed, checks, abuse) import tu day, khong tu viet lai.
Gia tri mac dinh da doi chieu voi ma nguon DiagramIO (commit ca41f27):
  - PUT /diagrams/{id} BAT BUOC co diagramType; isPublic la boolean nguyen thuy => thieu thi bi dat ve false.
  - Tim kiem theo ten dung tham so `title`; token chia se nam o truong `shareToken`; role la view/edit.
contract.py kiem tra lai tren app dang chay va ghi contract.json de ghi de DEFAULTS (cho phien ban khac).
"""
import base64
import json
import os
import pathlib
import time
import uuid

BASE = pathlib.Path(os.environ.get("BENCH_BASE", "/kaggle/working/bench"))
HOST = os.environ.get("BENCH_HOST", "http://localhost:8080")
API = HOST + "/api/v1"
PASSWORD = "Bench#12345"
SEEDED_USERS = int(os.environ.get("BENCH_SEEDED_USERS", "100"))
TIMEOUT = float(os.environ.get("BENCH_HTTP_TIMEOUT", "30"))

DEFAULTS = {
    "register_keys": ["username", "email", "password"],
    "token_field": "accessToken",
    "refresh_field": "refreshToken",
    "refresh_body_key": "refreshToken",
    "id_field": "id",
    "version_field": "version",
    "public_field": "isPublic",
    "type_field": "diagramType",
    "update_extra": {},
    "version_body": {"note": "bench snapshot"},
    "version_id_field": "id",
    "share_view_body": {"role": "view"},
    "share_edit_body": {"role": "edit"},
    "share_token_field": "shareToken",
    "share_id_field": "id",
    "list_params": {"page": 0, "size": 20},
    "search_param": "title",
}
C = dict(DEFAULTS)
_p = pathlib.Path(__file__).with_name("contract.json")
if _p.exists():
    C.update(json.loads(_p.read_text()))


def set_host(host):
    """Doi host luc chay (cac script nhan --host)."""
    global HOST, API
    HOST, API = host, host + "/api/v1"


# ------------------------------------------------------------------ payload
def email(i):
    return f"bench_user_{i}@bench.local"


def username(i):
    return f"bench_user_{i}"


def register_body(i, email_=None, username_=None, password=PASSWORD):
    full = {"email": email_ or email(i), "username": username_ or username(i), "password": password}
    return {k: full[k] for k in C["register_keys"] if k in full}


def login_body(i, email_=None, password=PASSWORD):
    return {"email": email_ or email(i), "password": password}


def diagram_data(rng, n_nodes):
    n_nodes = max(int(n_nodes), 1)
    nodes = [{"id": f"n{k}", "type": "entity", "label": f"Entity{k}",
              "x": rng.randint(0, 2000), "y": rng.randint(0, 2000),
              "attrs": ["id:int", "name:string", "createdAt:date"]} for k in range(n_nodes)]
    edges = [{"id": f"e{k}", "from": f"n{k}", "to": f"n{k + 1}", "label": "rel"} for k in range(n_nodes - 1)]
    return {"nodes": nodes, "edges": edges}


def create_body(title, kind="UML"):
    return {"title": title, C["type_field"]: kind}


def update_body(title, data, version, kind="UML", public=False, **extra):
    """Body PUT day du. LUON gui diagramType va isPublic: thieu isPublic thi server dat ve false
    (owner se vo tinh go cong khai so do)."""
    b = {"title": title, "data": data, "version": version, C["type_field"]: kind, C["public_field"]: bool(public)}
    b.update(C["update_extra"])
    b.update(extra)
    return b


def items_of(js):
    """Lay danh sach phan tu tu response dang list hoac page."""
    if isinstance(js, list):
        return js
    if isinstance(js, dict):
        for k in ("content", "items", "data", "diagrams", "results"):
            if isinstance(js.get(k), list):
                return js[k]
    return []


def canon(obj):
    """JSON chuan hoa de so sanh noi dung (restore, toan ven)."""
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except ValueError:
            return obj
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


# ------------------------------------------------------------------ HTTP (requests)
_session = None


def _s():
    global _session
    if _session is None:
        import requests
        _session = requests.Session()
    return _session


def req(method, path, token=None, share=None, headers=None, timeout=None, **kw):
    """Goi API. path tuong doi voi /api/v1 (hoac URL day du). r.elapsed_s = thoi gian thuc (giay).
    requests.Timeout duoc nem ra cho noi goi quyet dinh (treo = FAIL, khong phai loi harness)."""
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    if share:
        h["X-Share-Token"] = share
    url = path if path.startswith("http") else API + path
    t0 = time.perf_counter()
    r = _s().request(method, url, headers=h, timeout=timeout or TIMEOUT, **kw)
    r.elapsed_s = time.perf_counter() - t0
    return r


def must(r, what, ok=(200, 201, 204)):
    if r.status_code not in ok:
        raise RuntimeError(f"{what}: HTTP {r.status_code} {r.text[:300]}")
    return r.json() if r.text else {}


def login_token(i=None, email_=None, password=PASSWORD):
    js = must(req("POST", "/auth/login", json=login_body(i or 0, email_=email_, password=password)), "login", (200,))
    return js[C["token_field"]], js


def new_user(tag, password=PASSWORD):
    """Tao tai khoan tam rieng cho test, tra ve email/token/refresh."""
    n = uuid.uuid4().hex[:10]
    em, un = f"{tag}_{n}@bench.local", f"{tag}_{n}"[:50]
    must(req("POST", "/auth/register", json=register_body(0, email_=em, username_=un, password=password)),
         "register", (200, 201))
    tok, js = login_token(email_=em, password=password)
    return {"email": em, "pw": password, "token": tok, "refresh": js.get(C["refresh_field"]), "json": js}


def make_diagram(token, title, data, kind="UML", public=False):
    """POST + PUT data. Tra ve {id, version, title, kind, data, public}."""
    d = must(req("POST", "/diagrams", token, json=create_body(title, kind)), "tao so do", (200, 201))
    did, ver = d[C["id_field"]], d[C["version_field"]]
    j = must(req("PUT", f"/diagrams/{did}", token, json=update_body(title, data, ver, kind, public)),
             "dat data so do", (200,))
    return {"id": did, "version": j[C["version_field"]], "title": title, "kind": kind, "data": data, "public": public}


def make_share(token, did, edit=False):
    """Tao link. Tra ve (token chia se, id link)."""
    body = C["share_edit_body"] if edit else C["share_view_body"]
    j = must(req("POST", f"/diagrams/{did}/shares", token, json=body), "tao link", (200, 201))
    return j[C["share_token_field"]], j.get(C["share_id_field"])


# ------------------------------------------------------------------ JWT
def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64e(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt_claims(token):
    return json.loads(b64d(token.split(".")[1]))


def tamper_signature(token):
    """Sua chu ky that su: doi 1 ky tu o GIUA chu ky (ky tu cuoi chi mang bit dem, doi no co the
    khong doi byte nao sau khi giai ma => test chap chon)."""
    h, p, s = token.split(".")
    i = len(s) // 2
    c = "A" if s[i] != "A" else "Q"
    return f"{h}.{p}.{s[:i]}{c}{s[i + 1:]}"


# ------------------------------------------------------------------ Locust: danh dau ket qua
def mark(r, expect, fields=()):
    """Dung cho catch_response cua Locust: sai status hoac thieu truong JSON => failure (P5).
    Tra ve dict JSON, hoac None neu that bai."""
    if r.status_code not in expect:
        r.failure(f"HTTP {r.status_code} (ky vong {sorted(expect)}) {r.text[:80]}")
        return None
    js = {}
    if fields:
        try:
            js = r.json()
        except Exception:
            r.failure("body khong phai JSON")
            return None
        if not isinstance(js, dict):
            js = {"_list": js}
        for f in fields:
            if f not in js:
                r.failure(f"thieu truong '{f}'")
                return None
    r.success()
    return js
