"""Danh muc case do theo TUNG API: thuong (normal) / dac biet (special) / bien (edge) + chuoi baseline.

Moi case khai bao:
  - API duoc DO (method, duong dan, auth, body) va trang thai + truong JSON ky vong (sai => tinh vao P5);
  - API CHUAN BI (chay 1 lan / user ao bang requests thuong => KHONG lot vao so do);
  - seed va muc tai mac dinh.
Locust chay lop CaseUser voi BENCH_CASE=<id>. Notebook goi cases.describe(id) de in truoc khi do.
Case la so lieu CHAN DOAN (giai thich P/R/S), khong phai thuoc do chinh trong scorecard.
"""
import json
import os
import random
import uuid

import api
from api import C, mark

CASE = os.environ.get("BENCH_CASE", "")
MANIFEST = os.environ.get("BENCH_MANIFEST", "")
M = json.load(open(MANIFEST)) if MANIFEST and os.path.exists(MANIFEST) else {}
_DATA = {}


def data(n):
    if n not in _DATA:
        _DATA[n] = api.diagram_data(random.Random(n), n)
    return _DATA[n]


def kb(n):
    return round(len(json.dumps(data(n))) / 1024, 1)


def blob(n_chars):
    return {"nodes": [{"id": "x", "label": "A" * n_chars}], "edges": []}


# ------------------------------------------------------------------ chuan bi (khong tinh vao so do)
def prep_diagram(tok, nodes=20, public=False):
    d = api.make_diagram(tok, "case-" + uuid.uuid4().hex[:8], data(nodes), "UML", public)
    return {"id": d["id"], "ver": d["version"], "title": d["title"], "kind": "UML", "public": public}


def prep_versions(tok, did, n):
    return [api.must(api.req("POST", f"/diagrams/{did}/versions", tok, json=C["version_body"]), "luu phien ban")
            [C["version_id_field"]] for _ in range(n)]


# ------------------------------------------------------------------ do (Locust)
def call(u, method, path, name, expect=None, fields=(), anon=False, headers=None, **kw):
    exp = expect or u.case["expect"]
    h = headers if headers is not None else ({} if anon else u.h)
    with u.client.request(method, path, name=name, headers=h, catch_response=True, **kw) as r:
        js = mark(r, exp, fields)
    return r, js


def put_and_track(u, name, payload_data, headers=None):
    """PUT cap nhat + theo doi version (owner hoac link EDIT)."""
    c = u.ctx
    _, js = call(u, "PUT", f"{P}/diagrams/{c['id']}", name, headers=headers, fields=(C["version_field"],),
                 json=api.update_body(c["title"], payload_data, c["ver"], c["kind"], c["public"]))
    if js:
        c["ver"] = js[C["version_field"]]


# ------------------------------------------------------------------ danh muc
CASES = {}
P = "/api/v1"
LOGIN_P = ("POST", f"{P}/auth/login", "-", "dang nhap 1 lan de lay JWT")
MK_P = [("POST", f"{P}/diagrams", "Bearer", "tao so do"), ("PUT", f"{P}/diagrams/{{id}}", "Bearer", "dat data (20 node)")]
PAGE = ("content",)
DIAG = (C["id_field"], C["version_field"], "data")


def case(cid, kind, title, apis, *, prep=(), seed="small", levels=(1, 20), expect=(200, 201), login=True,
         setup=None, note="", scenario=None):
    def deco(fn):
        CASES[cid] = dict(id=cid, kind=kind, title=title, apis=list(apis), prep=list(prep), seed=seed,
                          levels=tuple(levels), expect=tuple(expect), login=login, setup=setup, note=note,
                          step=fn, scenario=scenario)
        return fn
    return deco


def A(method, path, auth, body=""):
    return (method, f"{P}{path}", auth, body)


def S_DIAG(nodes=20, public=False):
    return lambda u: prep_diagram(u.tok, nodes, public)


def S_VERS(n):
    def f(u):
        d = prep_diagram(u.tok)
        d["vids"] = prep_versions(u.tok, d["id"], n)
        return d
    return f


def S_SHARE(edit):
    def f(u):
        d = prep_diagram(u.tok)
        d["tok"], _ = api.make_share(u.tok, d["id"], edit)
        return d
    return f


# ======================================================================= THUONG (normal)
@case("N01", "thuong", "Dang nhap", [A("POST", "/auth/login", "-", "email, password -> 200 + accessToken (BCrypt)")],
      expect=(200,), login=False, note="Moi vong la 1 lan dang nhap moi (chi phi BCrypt).")
def n01(u):
    call(u, "POST", f"{P}/auth/login", f"{P}/auth/login", anon=True, json=api.login_body(u.idx), fields=(C["token_field"],))


@case("N02", "thuong", "Tao so do", [A("POST", "/diagrams", "Bearer", "title, diagramType -> 201")], prep=[LOGIN_P], expect=(200, 201))
def n02(u):
    u.n = getattr(u, "n", 0) + 1
    call(u, "POST", f"{P}/diagrams", f"{P}/diagrams", json=api.create_body(f"case-{u.idx}-{u.n}", "UML" if u.n % 2 else "ERD"),
         fields=(C["id_field"], C["version_field"]))


@case("N03", "thuong", f"Cap nhat so do (data nho, 20 node ~{kb(20)} KB)",
      [A("PUT", "/diagrams/{id}", "Bearer", "title, diagramType, data(20 node), version, isPublic -> 200, version+1")],
      prep=[LOGIN_P, *MK_P], expect=(200,), setup=S_DIAG(20))
def n03(u):
    put_and_track(u, f"{P}/diagrams/[id]", data(20))


@case("N04", "thuong", "Luu phien ban (snapshot)", [A("POST", "/diagrams/{id}/versions", "Bearer", "body: note -> 201")],
      prep=[LOGIN_P, *MK_P], expect=(200, 201), setup=S_DIAG(20))
def n04(u):
    call(u, "POST", f"{P}/diagrams/{u.ctx['id']}/versions", f"{P}/diagrams/[id]/versions", json=C["version_body"],
         fields=(C["version_id_field"],))


@case("N05", "thuong", "Khoi phuc phien ban",
      [A("POST", "/diagrams/{id}/versions/{versionId}/restore", "Bearer", "khong body; tu luu ban sao luu roi chep du lieu cu")],
      prep=[LOGIN_P, *MK_P, ("POST", f"{P}/diagrams/{{id}}/versions", "Bearer", "luu 1 phien ban")],
      expect=(200, 201, 204), setup=S_VERS(1))
def n05(u):
    call(u, "POST", f"{P}/diagrams/{u.ctx['id']}/versions/{u.ctx['vids'][0]}/restore",
         f"{P}/diagrams/[id]/versions/[version_id]/restore", fields=(C["version_field"],))


@case("N06", "thuong", "Tao link chia se (VIEW)", [A("POST", "/diagrams/{id}/shares", "Bearer", "role=view -> shareToken")],
      prep=[LOGIN_P, *MK_P], expect=(200, 201), setup=S_DIAG(20))
def n06(u):
    call(u, "POST", f"{P}/diagrams/{u.ctx['id']}/shares", f"{P}/diagrams/[id]/shares", json=C["share_view_body"],
         fields=(C["share_token_field"],))


@case("N07", "thuong", "Mo link chia se (khach, khong dang nhap)", [A("GET", "/shares/{token}", "khong (anonymous)", "-> 200 + so do")],
      prep=[LOGIN_P, *MK_P, ("POST", f"{P}/diagrams/{{id}}/shares", "Bearer", "tao link VIEW")], expect=(200,), setup=S_SHARE(False))
def n07(u):
    call(u, "GET", f"{P}/shares/{u.ctx['tok']}", f"{P}/shares/[token]", anon=True, fields=("data",))


@case("N08", "thuong", "Xem chi tiet so do cua minh", [A("GET", "/diagrams/{id}", "Bearer", "-> 200 + data day du")],
      prep=[LOGIN_P, *MK_P], expect=(200,), setup=S_DIAG(20))
def n08(u):
    call(u, "GET", f"{P}/diagrams/{u.ctx['id']}", f"{P}/diagrams/[id]", fields=DIAG)


@case("N09", "thuong", "Danh sach so do cua toi (trang 0, 20/trang)", [A("GET", "/diagrams?page=0&size=20", "Bearer", "-> trang so do")],
      prep=[LOGIN_P], seed="tiny", expect=(200,), note="Seed tiny: ~5 so do / user; so voi S08/E08 tren seed large.")
def n09(u):
    call(u, "GET", f"{P}/diagrams", f"{P}/diagrams?list", params={**C["list_params"], "page": 0, "size": 20}, fields=PAGE)


@case("N10", "thuong", "Danh sach so do cong khai (trang 0)", [A("GET", "/diagrams/public?page=0&size=20", "khong (anonymous)", "-> trang")],
      seed="tiny", expect=(200,), login=False)
def n10(u):
    call(u, "GET", f"{P}/diagrams/public", f"{P}/diagrams/public", anon=True, params={**C["list_params"], "page": 0, "size": 20},
         fields=PAGE)


@case("N11", "thuong", "Lich su phien ban (5 ban)", [A("GET", "/diagrams/{id}/versions", "Bearer", "-> danh sach phien ban")],
      prep=[LOGIN_P, *MK_P, ("POST", f"{P}/diagrams/{{id}}/versions", "Bearer", "luu 5 phien ban")], expect=(200,), setup=S_VERS(5))
def n11(u):
    call(u, "GET", f"{P}/diagrams/{u.ctx['id']}/versions", f"{P}/diagrams/[id]/versions", fields=("_list",))


# ======================================================================= DAC BIET (special)
@case("S01", "dacbiet", f"Cap nhat so do voi data TRUNG BINH (150 node ~{kb(150)} KB)",
      [A("PUT", "/diagrams/{id}", "Bearer", f"data 150 node (~{kb(150)} KB)")], prep=[LOGIN_P, *MK_P], expect=(200,), setup=S_DIAG(20),
      note="So voi N03: chi phi tang theo kich thuoc data.")
def s01(u):
    put_and_track(u, f"{P}/diagrams/[id]", data(150))


@case("S02", "dacbiet", f"Cap nhat so do voi data LON (400 node ~{kb(400)} KB)",
      [A("PUT", "/diagrams/{id}", "Bearer", f"data 400 node (~{kb(400)} KB)")], prep=[LOGIN_P, *MK_P], expect=(200,), setup=S_DIAG(20))
def s02(u):
    put_and_track(u, f"{P}/diagrams/[id]", data(400))


@case("S03", "dacbiet", "Sua so do qua link EDIT (khong dung Bearer)",
      [A("PUT", "/diagrams/{id}", "X-Share-Token (EDIT)", "title, diagramType, data, version")],
      prep=[LOGIN_P, *MK_P, ("POST", f"{P}/diagrams/{{id}}/shares", "Bearer", "tao link EDIT")], expect=(200,), setup=S_SHARE(True),
      note="Duong xac thuc khac (token chia se thay vi JWT).")
def s03(u):
    put_and_track(u, f"{P}/diagrams/[id] (share)", data(20), headers={"X-Share-Token": u.ctx["tok"]})


@case("S04", "dacbiet", "Xem so do qua link VIEW (khach)", [A("GET", "/diagrams/{id}", "X-Share-Token (VIEW)", "-> 200")],
      prep=[LOGIN_P, *MK_P, ("POST", f"{P}/diagrams/{{id}}/shares", "Bearer", "tao link VIEW")], expect=(200,), setup=S_SHARE(False))
def s04(u):
    call(u, "GET", f"{P}/diagrams/{u.ctx['id']}", f"{P}/diagrams/[id] (share)", headers={"X-Share-Token": u.ctx["tok"]}, fields=DIAG)


@case("S05", "dacbiet", "Xem so do CONG KHAI (khach, khong token)", [A("GET", "/diagrams/{id}", "khong (anonymous)", "isPublic=true -> 200")],
      prep=[LOGIN_P, ("POST", f"{P}/diagrams", "Bearer", "tao so do"), ("PUT", f"{P}/diagrams/{{id}}", "Bearer", "dat data + isPublic=true")],
      expect=(200,), setup=S_DIAG(20, True))
def s05(u):
    call(u, "GET", f"{P}/diagrams/{u.ctx['id']}", f"{P}/diagrams/[id] (public)", anon=True, fields=DIAG)


@case("S06", "dacbiet", "Tim kiem theo ten (co ket qua)", [A("GET", "/diagrams?title=<tu khoa>&page=0&size=20", "Bearer", "tu khoa tu tieu de da seed")],
      prep=[LOGIN_P], seed="tiny", expect=(200,), note="LIKE '%...%' thuong khong dung index: so voi seed large.")
def s06(u):
    term = random.choice(M.get("search_terms") or ["Shop"])
    call(u, "GET", f"{P}/diagrams", f"{P}/diagrams?search", params={**C["list_params"], C["search_param"]: term}, fields=PAGE)


@case("S07", "dacbiet", "Tim kiem KHONG co ket qua", [A("GET", "/diagrams?title=zzznomatch999", "Bearer", "-> trang rong")],
      prep=[LOGIN_P], seed="tiny", expect=(200,))
def s07(u):
    call(u, "GET", f"{P}/diagrams", f"{P}/diagrams?search-miss", params={**C["list_params"], C["search_param"]: "zzznomatch999"},
         fields=PAGE)


@case("S08", "dacbiet", "Danh sach trang cuoi (page=4, 20/trang) tren seed large", [A("GET", "/diagrams?page=4&size=20", "Bearer", "~100 so do / user")],
      prep=[LOGIN_P], seed="large", expect=(200,), note="Phan trang sau: OFFSET lon.")
def s08(u):
    call(u, "GET", f"{P}/diagrams", f"{P}/diagrams?last-page", params={**C["list_params"], "page": 4, "size": 20}, fields=PAGE)


@case("S09", "dacbiet", "Khoi phuc tren so do co NHIEU phien ban (50)",
      [A("POST", "/diagrams/{id}/versions/{versionId}/restore", "Bearer", "phien ban giua; so do co 50 phien ban")],
      prep=[LOGIN_P, *MK_P, ("POST", f"{P}/diagrams/{{id}}/versions", "Bearer", "luu 50 phien ban")], expect=(200, 201, 204), setup=S_VERS(50))
def s09(u):
    call(u, "POST", f"{P}/diagrams/{u.ctx['id']}/versions/{u.ctx['vids'][25]}/restore",
         f"{P}/diagrams/[id]/versions/[version_id]/restore", fields=(C["version_field"],))


@case("S10", "dacbiet", "Lich su phien ban DAI (100 ban)", [A("GET", "/diagrams/{id}/versions", "Bearer", "so do co 100 phien ban")],
      prep=[LOGIN_P, *MK_P, ("POST", f"{P}/diagrams/{{id}}/versions", "Bearer", "luu 100 phien ban")], expect=(200,), setup=S_VERS(100),
      note="Neu response kem data tung ban thi kich thuoc/thoi gian tang rat nhanh.")
def s10(u):
    call(u, "GET", f"{P}/diagrams/{u.ctx['id']}/versions", f"{P}/diagrams/[id]/versions (100)", fields=("_list",))


# ======================================================================= BIEN (edge)
@case("E01", "bien", "PUT voi version CU -> 409 (xung dot)", [A("PUT", "/diagrams/{id}", "Bearer", "version = hien tai - 1 -> 409")],
      prep=[LOGIN_P, *MK_P], expect=(409,), setup=S_DIAG(20), note="Chi phi duong tu choi (optimistic lock); version khong doi.")
def e01(u):
    c = u.ctx
    call(u, "PUT", f"{P}/diagrams/{c['id']}", f"{P}/diagrams/[id] (stale)",
         json=api.update_body(c["title"], data(20), c["ver"] - 1, c["kind"]))


@case("E02", "bien", "JWT sai -> 401", [A("GET", "/users/me", "Bearer RAC", "-> 401")], expect=(401,), login=False)
def e02(u):
    call(u, "GET", f"{P}/users/me", f"{P}/users/me (bad token)", headers={"Authorization": "Bearer not.a.jwt"})


@case("E03", "bien", "Link chia se KHONG ton tai -> 404", [A("GET", "/shares/{token ngau nhien}", "khong", "-> 404")], expect=(404,), login=False)
def e03(u):
    call(u, "GET", f"{P}/shares/{uuid.uuid4().hex}", f"{P}/shares/[token] (missing)", anon=True)


@case("E04", "bien", "So do KHONG ton tai -> 404", [A("GET", "/diagrams/{uuid ngau nhien}", "Bearer", "-> 404")],
      prep=[LOGIN_P], expect=(404,))
def e04(u):
    call(u, "GET", f"{P}/diagrams/{uuid.uuid4()}", f"{P}/diagrams/[id] (missing)")


@case("E05", "bien", "Dang nhap SAI mat khau -> 401", [A("POST", "/auth/login", "-", "mat khau sai -> 401 (van ton BCrypt)")],
      expect=(401,), login=False, note="Chi phi duong that bai (be mat do mat khau/DoS).")
def e05(u):
    call(u, "POST", f"{P}/auth/login", f"{P}/auth/login (wrong pw)", anon=True,
         json={"email": api.email(u.idx), "password": "Wrong#12345"})


@case("E06", "bien", "PUT data ~1.9 MB (sat gioi han 2 MB)", [A("PUT", "/diagrams/{id}", "Bearer", "body ~1.9 MB -> 200")],
      prep=[LOGIN_P, *MK_P], levels=(1, 5), expect=(200,), setup=S_DIAG(20), note="Chi 1 va 5 user: moi request ~1.9 MB.")
def e06(u):
    put_and_track(u, f"{P}/diagrams/[id] (1.9MB)", blob(1_900_000))


@case("E07", "bien", "PUT data > 2 MB -> bi tu choi (400/413/422)", [A("PUT", "/diagrams/{id}", "Bearer", "body ~2.1 MB -> 4xx")],
      prep=[LOGIN_P, *MK_P], levels=(1, 5), expect=(400, 413, 422), setup=S_DIAG(20),
      note="Server co doc het body truoc khi tu choi khong (thoi gian + CPU duong tu choi).")
def e07(u):
    c = u.ctx
    call(u, "PUT", f"{P}/diagrams/{c['id']}", f"{P}/diagrams/[id] (2.1MB)",
         json=api.update_body(c["title"], blob(2_100_000), c["ver"], c["kind"]))


@case("E08", "bien", "Danh sach size=100 (toi da) tren seed large", [A("GET", "/diagrams?page=0&size=100", "Bearer", "~100 so do / trang")],
      prep=[LOGIN_P], seed="large", expect=(200,))
def e08(u):
    call(u, "GET", f"{P}/diagrams", f"{P}/diagrams?size=100", params={**C["list_params"], "page": 0, "size": 100}, fields=PAGE)


@case("E09", "bien", "Danh sach size=101 (vuot gioi han)", [A("GET", "/diagrams?page=0&size=101", "Bearer", "-> 400, hoac 200 nhung <= 100 phan tu")],
      prep=[LOGIN_P], expect=(200, 400, 422), note="200 chi hop le neu server cat con <= 100 phan tu.")
def e09(u):
    with u.client.request("GET", f"{P}/diagrams", name=f"{P}/diagrams?size=101", headers=u.h, catch_response=True,
                          params={**C["list_params"], "page": 0, "size": 101}) as r:
        if r.status_code == 200 and len(api.items_of(r.json())) > 100:
            r.failure(f"tra {len(api.items_of(r.json()))} phan tu > 100")
        else:
            mark(r, (200, 400, 422))


@case("E10", "bien", "Tranh chap: nhieu user cung sua MOT so do", [A("GET", "/diagrams/{hot}", "X-Share-Token (EDIT)", "lay version khi bi 409"),
                                                                    A("PUT", "/diagrams/{hot}", "X-Share-Token (EDIT)", "200 hoac 409 (ca hai hop le)")],
      prep=[LOGIN_P, ("POST", f"{P}/diagrams", "Bearer", "tao so do hot"), ("PUT", f"{P}/diagrams/{{id}}", "Bearer", "dat data"),
            ("POST", f"{P}/diagrams/{{id}}/shares", "Bearer", "tao link EDIT")],
      levels=(10, 50), scenario="hot", note="Kich ban HotUser (= S3). Bat bien: cap nhat bi MAT = 0, khong PUT cu nao duoc chap nhan.")
def e10(u):
    pass


@case("E11", "bien", "Danh sach cua tai khoan RONG (0 so do)", [A("GET", "/diagrams?page=0&size=20", "Bearer", "tai khoan chua co so do -> trang rong")],
      prep=[LOGIN_P], seed="small", expect=(200,))
def e11(u):
    call(u, "GET", f"{P}/diagrams", f"{P}/diagrams?empty", params={**C["list_params"], "page": 0, "size": 20}, fields=PAGE)


@case("E12", "bien", "Tao so do voi title DUNG 255 ky tu (bien tren hop le)", [A("POST", "/diagrams", "Bearer", "title 255 ky tu -> 201")],
      prep=[LOGIN_P], expect=(200, 201))
def e12(u):
    call(u, "POST", f"{P}/diagrams", f"{P}/diagrams (title 255)", json=api.create_body("T" * 255, "UML"), fields=(C["id_field"],))


@case("E13", "bien", "Tao so do voi title 256 ky tu (vuot bien)", [A("POST", "/diagrams", "Bearer", "title 256 ky tu -> 400/422")],
      prep=[LOGIN_P], expect=(400, 422))
def e13(u):
    call(u, "POST", f"{P}/diagrams", f"{P}/diagrams (title 256)", json=api.create_body("T" * 256, "UML"))


@case("C00", "chuoi", "CHUOI 5 BUOC cua baseline (muc 1/10/50/100 user)",
      [A("POST", "/diagrams", "Bearer", "1. tao so do"), A("PUT", "/diagrams/{id}", "Bearer", "2a. sua (data 20 node)"),
       A("POST", "/diagrams/{id}/versions", "Bearer", "2b. luu phien ban"),
       A("POST", "/diagrams/{id}/versions/{versionId}/restore", "Bearer", "3. khoi phuc"),
       A("POST", "/diagrams/{id}/shares", "Bearer", "4. tao link VIEW"), A("GET", "/shares/{token}", "khong", "5. mo link")],
      prep=[LOGIN_P], levels=(1, 10, 50, 100), scenario="core", note="Kich ban chinh cua P1-P5, R1-R6.")
def c00(u):
    pass


# ------------------------------------------------------------------ in ra
KIND = {"thuong": "THUONG", "dacbiet": "DAC BIET", "bien": "BIEN", "chuoi": "CHUOI BASELINE"}


def describe(cid):
    c = CASES[cid]
    print("=" * 100)
    print(f"{c['id']} | {KIND[c['kind']]} | {c['title']}")
    exp = ", ".join(map(str, c["expect"])) if not c["scenario"] else "theo kich ban " + c["scenario"]
    print(f"   seed: {c['seed']}   muc tai: {', '.join(map(str, c['levels']))} user   ky vong: {exp}")
    print("   API duoc DO:")
    for m, p, a, b in c["apis"]:
        print(f"     {m:<5} {p:<58} auth: {a:<22} {b}")
    if c["prep"]:
        print("   API chuan bi (1 lan / user ao, KHONG tinh vao so do):")
        for m, p, a, b in c["prep"]:
            print(f"     {m:<5} {p:<58} auth: {a:<22} {b}")
    if c["note"]:
        print("   ghi chu:", c["note"])
    print("-" * 100)


def catalogue():
    return [(cid, KIND[c["kind"]], c["title"], "; ".join(f"{m} {p.replace(P, '')}" for m, p, _, _ in c["apis"]), c["seed"])
            for cid, c in CASES.items()]
