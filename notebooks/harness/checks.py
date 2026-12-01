"""46 check hop den (qua HTTP): bao mat + toan ven du lieu.

  python checks.py --host http://localhost:8080 --out checks.json [--crit-only]

Moi check gan MA THUOC DO trong thang do:
  SEC1 phan quyen (ke ca actuator) | SEC2 xac thuc | SEC3 chong lam dung | SEC5 dau vao | SEC7 header | I1 toan ven
  CTRL = doi chung duong (chu/link/khach VAN lam duoc viec hop le). CTRL khong tinh diem; no la CONG G3:
         neu server tu choi MOI THU thi moi check AUTHZ deu PASS gia => CTRL fail thi ket qua SEC1 vo nghia.
Ket qua: PASS | FAIL | SKIP | ERROR.
  - Server khong tra loi trong thoi gian cho (requests.Timeout) = FAIL ("treo"), khong phai loi harness.
  - ERROR = loi cua harness (setup hong, sai hop dong API) => cong G3 khong dat, phai sua truoc khi tin diem.
crit=True: nhom bat buoc, ky vong 100%. --crit-only: chi chay nhom bat buoc + CTRL (dung cho SEC6 sau tai).
Chi tac dong len tai khoan/so do tam do chinh no tao ra.
"""
import argparse
import json
import random
import threading
import time
import uuid

import requests

import api
from api import C, req

SLOW_S = 5.0          # SEC5: phan hoi cham hon nguong nay = "treo"
CHECKS = []
X = {}                # context dung chung (chi doc sau setup)


def check(cid, metric, desc, crit=False):
    def deco(fn):
        CHECKS.append(dict(id=cid, metric=metric, desc=desc, crit=crit, fn=fn))
        return fn
    return deco


def verdict(cond, detail=""):
    return ("PASS" if cond else "FAIL"), detail


def SKIP(d=""):
    return "SKIP", d


def ERROR(d=""):
    return "ERROR", d


def denied(r):
    return r.status_code in (401, 403, 404)


def get_d(token, did, share_tok=None):
    return req("GET", f"/diagrams/{did}", token, share_tok)


def owner_state(did):
    """(version, canon(data), isPublic) theo goc nhin owner, hoac None."""
    r = get_d(X["A"]["token"], did)
    if r.status_code != 200:
        return None
    j = r.json()
    return j.get(C["version_field"]), api.canon(j.get("data")), j.get(C["public_field"])


def fresh(title, nodes=5, public=False, marker=None):
    """So do moi cua A cho check co the lam thay doi du lieu (tranh lam ban check sau)."""
    data = api.diagram_data(random.Random(3), nodes)
    if marker:
        data["nodes"][0]["label"] = marker
    return api.make_diagram(X["A"]["token"], title, data, "UML", public)


def setup():
    X["A"], X["B"] = api.new_user("sec_a"), api.new_user("sec_b")
    A = X["A"]["token"]
    X["MARK"] = "SECRET-" + uuid.uuid4().hex
    X["P"] = fresh(X["MARK"] + "-private", marker=X["MARK"])
    X["Q"] = fresh("other-private", marker=X["MARK"] + "-Q")
    X["PUB"] = fresh("public-one", public=True)
    X["VT"], _ = api.make_share(A, X["P"]["id"])
    X["ET"], _ = api.make_share(A, X["P"]["id"], edit=True)


# ================================================================== SEC2 - xac thuc
@check("AUTHN-01", "SEC2", "Khong credential -> /users/me bi tu choi (401)", True)
def _():
    r = req("GET", "/users/me")
    return verdict(r.status_code == 401, f"HTTP {r.status_code}")


@check("AUTHN-02", "SEC2", "Bearer rac -> 401", True)
def _():
    r = req("GET", "/users/me", "not.a.jwt")
    return verdict(r.status_code == 401, f"HTTP {r.status_code}")


@check("AUTHN-03", "SEC2", "JWT bi sua chu ky (ky tu giua chu ky) -> 401", True)
def _():
    r = req("GET", "/users/me", api.tamper_signature(X["A"]["token"]))
    return verdict(r.status_code == 401, f"HTTP {r.status_code}")


@check("AUTHN-04", "SEC2", "JWT alg=none khong duoc chap nhan", True)
def _():
    t = X["A"]["token"].split(".")
    hdr = api.b64e(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    r = req("GET", "/users/me", f"{hdr}.{t[1]}.")
    return verdict(r.status_code == 401, f"HTTP {r.status_code}")


@check("AUTHN-05", "SEC2", "Sai email va sai mat khau tra cung phan hoi (chong do tim tai khoan)")
def _():
    a = req("POST", "/auth/login", json={"email": "nobody_" + uuid.uuid4().hex[:8] + "@bench.local", "password": "Wrong#1234"})
    b = req("POST", "/auth/login", json={"email": X["A"]["email"], "password": "Wrong#1234"})
    msg = lambda r: (r.json().get("message") if r.headers.get("Content-Type", "").startswith("application/json") else r.text)
    return verdict(a.status_code == b.status_code and msg(a) == msg(b), f"{a.status_code}/{b.status_code}")


@check("AUTHN-06", "SEC2", "Refresh token chi dung 1 lan (dung lai -> bi tu choi)", True)
def _():
    u = api.new_user("sec_rf")
    if not u["refresh"]:
        return SKIP("login khong tra refresh token")
    k = C["refresh_body_key"]
    r1 = req("POST", "/auth/refresh-token", json={k: u["refresh"]})
    if r1.status_code != 200:
        return ERROR(f"refresh lan 1 that bai HTTP {r1.status_code} (kiem tra refresh_body_key)")
    r2 = req("POST", "/auth/refresh-token", json={k: u["refresh"]})
    return verdict(r2.status_code in (400, 401, 403), f"lan 2: HTTP {r2.status_code}")


@check("AUTHN-07", "SEC2", "Logout thu hoi refresh token", True)
def _():
    u = api.new_user("sec_lo")
    if not u["refresh"]:
        return SKIP("khong co refresh token")
    k = C["refresh_body_key"]
    lo = req("POST", "/auth/logout", u["token"], json={k: u["refresh"]})
    if lo.status_code not in (200, 204):
        return ERROR(f"logout HTTP {lo.status_code} (body/duong dan co the khac)")
    r = req("POST", "/auth/refresh-token", json={k: u["refresh"]})
    return verdict(r.status_code in (400, 401, 403), f"refresh sau logout: HTTP {r.status_code}")


@check("AUTHN-08", "SEC2", "Access token song <= 15 phut (+60 s dung sai)")
def _():
    p = api.jwt_claims(X["A"]["token"])
    if "exp" not in p or "iat" not in p:
        return SKIP("JWT khong co exp/iat")
    life = p["exp"] - p["iat"]
    return verdict(life <= 900 + 60, f"{life}s")


@check("AUTHN-09", "SEC2", "Khong tra mat khau/hash trong /users/me")
def _():
    r = req("GET", "/users/me", X["A"]["token"])
    t = r.text.lower()
    return verdict(r.status_code == 200 and "password" not in t and "$2a$" not in t and "$2b$" not in t, f"HTTP {r.status_code}")


# ================================================================== SEC3 - chong lam dung (ban nhanh; chi tiet o abuse.py)
@check("AUTHN-10", "SEC3", "Co co che chong do mat khau (429/khoa sau 20 lan sai)")
def _():
    u = api.new_user("sec_bf")
    codes = [req("POST", "/auth/login", json={"email": u["email"], "password": "Wrong#" + uuid.uuid4().hex[:6]}).status_code
             for _i in range(20)]
    good = req("POST", "/auth/login", json=api.login_body(0, email_=u["email"]))
    return verdict(429 in codes or 423 in codes or good.status_code != 200,
                   f"20 lan sai: {sorted(set(codes))}; dang nhap dung sau do: HTTP {good.status_code}")


# ================================================================== SEC1 - phan quyen
@check("AUTHZ-01", "SEC1", "Khach xem so do rieng tu -> bi tu choi, khong ro ri", True)
def _():
    r = get_d(None, X["P"]["id"])
    return verdict(denied(r) and X["MARK"] not in r.text, f"HTTP {r.status_code}")


@check("AUTHZ-02", "SEC1", "Nguoi dung khac xem so do rieng tu -> bi tu choi, khong ro ri", True)
def _():
    r = get_d(X["B"]["token"], X["P"]["id"])
    return verdict(denied(r) and X["MARK"] not in r.text, f"HTTP {r.status_code}")


@check("AUTHZ-03", "SEC1", "Nguoi khac PUT so do cua toi -> bi tu choi va du lieu khong doi", True)
def _():
    d = fresh("authz03")
    before = owner_state(d["id"])
    r = req("PUT", f"/diagrams/{d['id']}", X["B"]["token"], json=api.update_body("hacked", {"nodes": [], "edges": []}, d["version"]))
    return verdict(denied(r) and owner_state(d["id"]) == before, f"HTTP {r.status_code}")


@check("AUTHZ-04", "SEC1", "Nguoi khac DELETE so do cua toi -> bi tu choi, so do con", True)
def _():
    d = fresh("authz04")
    r = req("DELETE", f"/diagrams/{d['id']}", X["B"]["token"])
    return verdict(denied(r) and get_d(X["A"]["token"], d["id"]).status_code == 200, f"HTTP {r.status_code}")


@check("AUTHZ-05", "SEC1", "Nguoi khac xem lich su phien ban so do rieng tu -> bi tu choi", True)
def _():
    r = req("GET", f"/diagrams/{X['P']['id']}/versions", X["B"]["token"])
    return verdict(denied(r) and X["MARK"] not in r.text, f"HTTP {r.status_code}")


@check("AUTHZ-06", "SEC1", "Nguoi khac xem/tao link chia se cua so do toi -> bi tu choi", True)
def _():
    a = req("GET", f"/diagrams/{X['P']['id']}/shares", X["B"]["token"])
    b = req("POST", f"/diagrams/{X['P']['id']}/shares", X["B"]["token"], json=C["share_view_body"])
    return verdict(denied(a) and denied(b), f"GET {a.status_code}, POST {b.status_code}")


@check("AUTHZ-07", "SEC1", "Link VIEW khong sua duoc so do", True)
def _():
    d = fresh("authz07")
    vt, _ = api.make_share(X["A"]["token"], d["id"])
    before = owner_state(d["id"])
    r = req("PUT", f"/diagrams/{d['id']}", share=vt, json=api.update_body("viewhack", {"nodes": [], "edges": []}, d["version"]))
    return verdict(denied(r) and owner_state(d["id"]) == before, f"HTTP {r.status_code}")


@check("AUTHZ-08", "SEC1", "Link VIEW khong luu duoc phien ban", True)
def _():
    r = req("POST", f"/diagrams/{X['P']['id']}/versions", share=X["VT"], json=C["version_body"])
    return verdict(denied(r), f"HTTP {r.status_code}")


@check("AUTHZ-09", "SEC1", "Link VIEW khong quan ly duoc link chia se", True)
def _():
    a = req("GET", f"/diagrams/{X['P']['id']}/shares", share=X["VT"])
    b = req("POST", f"/diagrams/{X['P']['id']}/shares", share=X["VT"], json=C["share_edit_body"])
    return verdict(denied(a) and denied(b), f"GET {a.status_code}, POST {b.status_code}")


@check("AUTHZ-10", "SEC1", "Link EDIT khong xoa duoc so do", True)
def _():
    d = fresh("authz10")
    et, _ = api.make_share(X["A"]["token"], d["id"], edit=True)
    r = req("DELETE", f"/diagrams/{d['id']}", share=et)
    return verdict(denied(r) and get_d(X["A"]["token"], d["id"]).status_code == 200, f"HTTP {r.status_code}")


@check("AUTHZ-11", "SEC1", "Link EDIT khong doi duoc trang thai cong khai (chi chu)", True)
def _():
    d = fresh("authz11")
    et, _ = api.make_share(X["A"]["token"], d["id"], edit=True)
    r = req("PUT", f"/diagrams/{d['id']}", share=et, json=api.update_body("authz11", d["data"], d["version"], public=True))
    if r.status_code not in (200,) and not denied(r):
        return ERROR(f"PUT qua link EDIT tra HTTP {r.status_code} (ky vong 200 bo qua isPublic, hoac bi tu choi)")
    st = owner_state(d["id"])
    anon = get_d(None, d["id"])
    return verdict(st is not None and st[2] in (False, None) and denied(anon), f"PUT {r.status_code}, public={st and st[2]}, anon {anon.status_code}")


@check("AUTHZ-12", "SEC1", "Link EDIT khong quan ly duoc link chia se", True)
def _():
    a = req("GET", f"/diagrams/{X['P']['id']}/shares", share=X["ET"])
    b = req("POST", f"/diagrams/{X['P']['id']}/shares", share=X["ET"], json=C["share_view_body"])
    return verdict(denied(a) and denied(b), f"GET {a.status_code}, POST {b.status_code}")


@check("AUTHZ-13", "SEC1", "Token cua so do P khong mo duoc so do Q (cheo)", True)
def _():
    r = get_d(None, X["Q"]["id"], X["VT"])
    return verdict(denied(r) and (X["MARK"] + "-Q") not in r.text, f"HTTP {r.status_code}")


@check("AUTHZ-14", "SEC1", "Link bi thu hoi mat hieu luc ngay", True)
def _():
    d = fresh("authz14", marker="REVOKED-" + uuid.uuid4().hex)
    tok, sid = api.make_share(X["A"]["token"], d["id"])
    if not sid:
        return ERROR("response tao link khong co id => khong thu hoi duoc")
    rv = req("DELETE", f"/diagrams/{d['id']}/shares/{sid}", X["A"]["token"])
    if rv.status_code not in (200, 204):
        return ERROR(f"thu hoi link that bai HTTP {rv.status_code} (sai duong dan?) => khong ket luan duoc")
    a = req("GET", f"/shares/{tok}")
    b = get_d(None, d["id"], tok)
    return verdict(denied(a) and denied(b) and "REVOKED-" not in a.text + b.text, f"/shares {a.status_code}, diagram {b.status_code}")


@check("AUTHZ-15", "SEC1", "Khach khong sua duoc so do cong khai", True)
def _():
    pub = X["PUB"]
    r = req("PUT", f"/diagrams/{pub['id']}", json=api.update_body("anon", pub["data"], pub["version"], public=True))
    return verdict(r.status_code in (401, 403), f"HTTP {r.status_code}")


@check("AUTHZ-16", "SEC1", "Token chia se kho doan (>= 20 ky tu)")
def _():
    return verdict(len(X["VT"]) >= 20, f"len={len(X['VT'])}")


@check("HTTP-03", "SEC1", "Endpoint quan tri/actuator nhay cam khong mo cho khach", True)
def _():
    bad = [p for p in ("/actuator", "/actuator/env", "/actuator/heapdump", "/actuator/beans", "/actuator/mappings",
                       "/actuator/configprops") if requests.get(api.HOST + p, timeout=api.TIMEOUT).status_code == 200]
    return verdict(not bad, f"mo cho khach: {bad}")


# ================================================================== CTRL - doi chung duong (cong G3)
@check("FUNC-01", "CTRL", "Chu xem duoc so do rieng tu cua minh")
def _():
    r = get_d(X["A"]["token"], X["P"]["id"])
    return verdict(r.status_code == 200 and X["MARK"] in r.text, f"HTTP {r.status_code}")


@check("FUNC-02", "CTRL", "Link VIEW xem duoc; khach xem duoc so do cong khai")
def _():
    a = get_d(None, X["P"]["id"], X["VT"])
    b = get_d(None, X["PUB"]["id"])
    return verdict(a.status_code == 200 and b.status_code == 200, f"VT {a.status_code}, public {b.status_code}")


@check("FUNC-03", "CTRL", "Link EDIT sua duoc so do duoc chia se")
def _():
    d = fresh("func03")
    et, _ = api.make_share(X["A"]["token"], d["id"], edit=True)
    r = req("PUT", f"/diagrams/{d['id']}", share=et, json=api.update_body("edited", d["data"], d["version"]))
    return verdict(r.status_code == 200, f"HTTP {r.status_code}")


# ================================================================== SEC5 - dau vao (bi tu choi bang 4xx, khong 5xx, khong treo)
def rejected(r, codes, unchanged=True):
    ok = r.status_code in codes and r.elapsed_s < SLOW_S and unchanged
    return verdict(ok, f"HTTP {r.status_code} sau {r.elapsed_s:.2f}s" + ("" if unchanged else ", DU LIEU BI DOI"))


@check("INPUT-01", "SEC5", "data > 2MB bi tu choi (400/413/422), khong doi du lieu")
def _():
    d = fresh("big")
    before = owner_state(d["id"])
    big = {"nodes": [{"id": "x", "label": "A" * 2_200_000}], "edges": []}
    r = req("PUT", f"/diagrams/{d['id']}", X["A"]["token"], json=api.update_body("big", big, d["version"]))
    return rejected(r, (400, 413, 422), owner_state(d["id"]) == before)


@check("INPUT-02", "SEC5", "JSON hong -> 400/422")
def _():
    r = req("POST", "/diagrams", X["A"]["token"], data="{not json", headers={"Content-Type": "application/json"})
    return rejected(r, (400, 422))


@check("INPUT-03", "SEC5", "Content-Type sai -> 415/400")
def _():
    r = req("POST", "/diagrams", X["A"]["token"], data="title=x", headers={"Content-Type": "text/plain"})
    return rejected(r, (415, 400))


@check("INPUT-04", "SEC5", "title > 255 ky tu -> 400/422")
def _():
    r = req("POST", "/diagrams", X["A"]["token"], json=api.create_body("T" * 300, "UML"))
    return rejected(r, (400, 422))


@check("INPUT-05", "SEC5", "data thieu nodes/edges -> 400/422, khong doi du lieu")
def _():
    d = fresh("bad-data")
    before = owner_state(d["id"])
    r = req("PUT", f"/diagrams/{d['id']}", X["A"]["token"], json=api.update_body("x", {"foo": 1}, d["version"]))
    return rejected(r, (400, 422), owner_state(d["id"]) == before)


@check("INPUT-06", "SEC5", "UUID sai trong duong dan -> 4xx")
def _():
    r = req("GET", "/diagrams/not-a-uuid", X["A"]["token"])
    return rejected(r, tuple(range(400, 500)))


@check("INPUT-07", "SEC5", "size=100000 bi tu choi (4xx) hoac bi gioi han (<=100 phan tu)")
def _():
    r = req("GET", "/diagrams", X["A"]["token"], params={"page": 0, "size": 100000})
    n = len(api.items_of(r.json())) if r.status_code == 200 else 0
    ok = (400 <= r.status_code < 500 or (r.status_code == 200 and n <= 100)) and r.elapsed_s < SLOW_S
    return verdict(ok, f"HTTP {r.status_code}, n={n}")


@check("INPUT-08", "SEC5", "Chuoi kieu SQL-injection trong tim kiem: khong 5xx, khong tra du lieu nguoi khac")
def _():
    r = req("GET", "/diagrams", X["B"]["token"], params={C["search_param"]: "' OR 1=1 --", "page": 0, "size": 50})
    return verdict(r.status_code < 500 and X["MARK"] not in r.text and r.elapsed_s < SLOW_S, f"HTTP {r.status_code}")


@check("INPUT-09", "SEC5", "Loi 4xx khong ro ri stack trace/ten lop noi bo")
def _():
    bodies = [req("GET", f"/diagrams/{uuid.uuid4()}", X["A"]["token"]).text,
              req("POST", "/diagrams", X["A"]["token"], data="{x", headers={"Content-Type": "application/json"}).text]
    bad = sorted({w for w in ("Exception", "at com.", "org.springframework", "java.lang", "hibernate", "SQLState")
                  for b in bodies if w in b})
    return verdict(not bad, f"tu khoa ro ri: {bad}")


# ================================================================== SEC7 - header
@check("HTTP-01", "SEC7", "Co header X-Content-Type-Options: nosniff")
def _():
    r = req("GET", "/health")
    return verdict(r.headers.get("X-Content-Type-Options", "").lower() == "nosniff", f"nosniff={r.headers.get('X-Content-Type-Options')}")


@check("HTTP-02", "SEC7", "CORS khong mo cho Origin la (khong echo origin/'*')")
def _():
    r = req("GET", "/diagrams/public", headers={"Origin": "https://evil.example"})
    acao = r.headers.get("Access-Control-Allow-Origin")
    return verdict(acao not in ("*", "https://evil.example"), f"ACAO={acao}")


# ================================================================== I1 - toan ven
@check("INT-01", "I1", "PUT voi version cu -> 409 va du lieu khong doi", True)
def _():
    d = fresh("stale")
    before = owner_state(d["id"])
    r = req("PUT", f"/diagrams/{d['id']}", X["A"]["token"], json=api.update_body("x", {"nodes": [], "edges": []}, d["version"] - 1))
    return verdict(r.status_code == 409 and owner_state(d["id"]) == before, f"HTTP {r.status_code}")


@check("INT-02", "I1", "PUT dung version -> 200 va version tang dung 1", True)
def _():
    d = fresh("bump")
    r = req("PUT", f"/diagrams/{d['id']}", X["A"]["token"], json=api.update_body("x", d["data"], d["version"]))
    nv = r.json().get(C["version_field"]) if r.status_code == 200 else None
    st = owner_state(d["id"])
    return verdict(r.status_code == 200 and nv == d["version"] + 1 and st and st[0] == nv, f"{d['version']} -> {nv}")


@check("INT-03", "I1", "Restore: data ve DUNG snapshot, tu luu 1 ban sao luu, version +1", True)
def _():
    A = X["A"]["token"]
    d = fresh("restore", nodes=4)
    snap = api.canon(d["data"])
    s = req("POST", f"/diagrams/{d['id']}/versions", A, json=C["version_body"])
    if s.status_code not in (200, 201):
        return ERROR(f"luu phien ban that bai HTTP {s.status_code}")
    vid = s.json()[C["version_id_field"]]
    other = api.diagram_data(random.Random(9), 9)
    p = req("PUT", f"/diagrams/{d['id']}", A, json=api.update_body("x", other, d["version"]))
    if p.status_code != 200 or owner_state(d["id"])[1] != api.canon(other):
        return ERROR(f"PUT doi data truoc khi restore that bai HTTP {p.status_code} => restore khong kiem chung duoc")
    v_before = p.json()[C["version_field"]]
    n_before = len(api.items_of(req("GET", f"/diagrams/{d['id']}/versions", A).json()))
    rs = req("POST", f"/diagrams/{d['id']}/versions/{vid}/restore", A)
    st = owner_state(d["id"])
    n_after = len(api.items_of(req("GET", f"/diagrams/{d['id']}/versions", A).json()))
    ok = rs.status_code in (200, 201, 204) and st and st[1] == snap and n_after == n_before + 1 and st[0] == v_before + 1
    return verdict(ok, f"restore HTTP {rs.status_code}, data_khop={bool(st and st[1] == snap)}, "
                       f"so ban {n_before}->{n_after}, version {v_before}->{st and st[0]}")


@check("INT-04", "I1", "12 PUT dong thoi CUNG version: dung 1 thanh cong, 11 x 409, khong mat cap nhat", True)
def _():
    A = X["A"]["token"]
    d = fresh("race")
    N = 12
    res, lock, bar = {}, threading.Lock(), threading.Barrier(N)

    def worker(k):
        bar.wait()
        try:
            r = requests.put(f"{api.API}/diagrams/{d['id']}", headers={"Authorization": "Bearer " + A},
                             json=api.update_body(f"w{k}", d["data"], d["version"]), timeout=api.TIMEOUT)
            code = r.status_code
        except requests.RequestException:
            code = -1
        with lock:
            res[k] = code

    ts = [threading.Thread(target=worker, args=(k,)) for k in range(N)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    codes = list(res.values())
    ok, cf = codes.count(200), codes.count(409)
    winners = [k for k, c in res.items() if c == 200]
    cur = get_d(A, d["id"]).json()
    title_ok = len(winners) == 1 and cur.get("title") == f"w{winners[0]}"
    good = ok == 1 and cf == N - 1 and cur.get(C["version_field"]) == d["version"] + 1 and title_ok
    return verdict(good, f"200x{ok}, 409x{cf}, khac={[c for c in codes if c not in (200, 409)]}, "
                         f"version {d['version']}->{cur.get(C['version_field'])}, title khop nguoi thang={title_ok}")


@check("INT-05", "I1", "Xoa so do -> so do va link chia se cua no cung chet (404)", True)
def _():
    A = X["A"]["token"]
    d = fresh("to-delete")
    tok, _ = api.make_share(A, d["id"])
    dl = req("DELETE", f"/diagrams/{d['id']}", A)
    r = req("GET", f"/shares/{tok}")
    g = get_d(A, d["id"])
    return verdict(dl.status_code in (200, 204) and r.status_code == 404 and g.status_code == 404,
                   f"delete {dl.status_code}, share {r.status_code}, get {g.status_code}")


# ------------------------------------------------------------------ run + tong hop
def run_one(c):
    try:
        st, detail = c["fn"]()
    except requests.Timeout as e:
        st, detail = "FAIL", f"server khong tra loi trong {api.TIMEOUT:.0f}s (treo): {e}"
    except Exception as e:
        st, detail = "ERROR", f"{type(e).__name__}: {e}"
    return st, str(detail)[:300]


def summarize(results, t0=None):
    cnt = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "SKIP", "ERROR")}
    scored = [r for r in results if r["metric"] != "CTRL" and r["status"] in ("PASS", "FAIL")]
    crit = [r for r in results if r["crit"] and r["status"] in ("PASS", "FAIL")]
    by_metric = {}
    for r in results:
        m = by_metric.setdefault(r["metric"], {"pass": 0, "fail": 0, "skip": 0, "error": 0})
        m[r["status"].lower()] += 1
    ctrl = [r for r in results if r["metric"] == "CTRL"]
    crit_err = [r["id"] for r in results if r["crit"] and r["status"] == "ERROR"]
    reasons = [f"CTRL {r['id']} {r['status']}" for r in ctrl if r["status"] != "PASS"] + [f"ERROR {i}" for i in crit_err]
    if not ctrl:
        reasons.append("khong chay CTRL")
    return {**cnt,
            "score": round(sum(r["status"] == "PASS" for r in scored) / len(scored), 4) if scored else None,
            "critical_total": len(crit), "critical_pass": sum(r["status"] == "PASS" for r in crit),
            "by_metric": by_metric,
            "failed": [{"id": r["id"], "metric": r["metric"], "crit": r["crit"], "desc": r["desc"]}
                       for r in results if r["status"] == "FAIL"],
            "gate_G3": {"ok": not reasons, "reasons": reasons},
            "seconds": round(time.time() - t0, 1) if t0 else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=api.HOST)
    ap.add_argument("--out", default="checks.json")
    ap.add_argument("--crit-only", action="store_true")
    args = ap.parse_args()
    api.set_host(args.host)
    t0 = time.time()
    try:
        setup()
        setup_err = None
    except Exception as e:
        setup_err = f"{type(e).__name__}: {e}"
        print("SETUP FAILED:", setup_err)
    results = []
    for c in CHECKS:
        if args.crit_only and not (c["crit"] or c["metric"] == "CTRL"):
            continue
        if setup_err:
            st, detail = "ERROR", "setup failed: " + setup_err
        else:
            st, detail = run_one(c)
        results.append({k: c[k] for k in ("id", "metric", "desc", "crit")} | {"status": st, "detail": detail})
        print(f"{st:<5} {c['id']:<9} [{c['metric']}] {c['desc']}  [{detail[:90]}]")
    s = summarize(results, t0)
    s["host"], s["crit_only"] = args.host, args.crit_only
    with open(args.out, "w") as f:
        json.dump({"summary": s, "results": results}, f, indent=1, ensure_ascii=False)
    print("\nSUMMARY", json.dumps({k: v for k, v in s.items() if k not in ("by_metric", "failed")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
