"""Kiem tra hop dong API (api.DEFAULTS) tren app dang chay; ghi harness/contract.json.

  python contract.py --host http://localhost:8080
Moi buoc dung gia tri mac dinh truoc; chi khi that bai moi thu cac bien the khac (cho phien ban sau doi API).
Buoc nao khong tim duoc => thoat ma 1 va in response de ban sua api.py.
"""
import argparse
import json
import pathlib
import random
import sys
import uuid

import api
from api import C

ap = argparse.ArgumentParser()
ap.add_argument("--host", default=api.HOST)
args = ap.parse_args()
api.set_host(args.host)
OUT = pathlib.Path(__file__).with_name("contract.json")
found, notes = {}, []


def die(msg, r=None):
    print("X", msg)
    if r is not None:
        print("   HTTP", r.status_code, r.text[:400])
    sys.exit(1)


def step(name, value):
    print(f"OK {name:<22} -> {value}")


def first_ok(candidates, call, ok=(200, 201)):
    """Thu lan luot; tra ve (ung vien, response) dau tien co status trong ok."""
    r = None
    for c in candidates:
        r = call(c)
        if r.status_code in ok:
            return c, r
        notes.append(f"{c}: HTTP {r.status_code} {r.text[:100]}")
    return None, r


tag = uuid.uuid4().hex[:8]
em, un, pw = f"bench_contract_{tag}@bench.local", f"bench_contract_{tag}", api.PASSWORD
full = {"email": em, "username": un, "password": pw, "fullName": "Bench Contract"}

# 1. register
keys, r = first_ok([C["register_keys"], ["email", "password"], ["email", "username", "password", "fullName"]],
                   lambda ks: api.req("POST", "/auth/register", json={k: full[k] for k in ks}))
if keys is None:
    die("khong dang ky duoc: " + " | ".join(notes), r)
found["register_keys"] = keys
step("register_keys", keys)

# 2. login
r = api.req("POST", "/auth/login", json={"email": em, "password": pw})
if r.status_code != 200:
    die("login that bai", r)
js = r.json()
tok_key = C["token_field"] if C["token_field"] in js else next((k for k in js if "access" in k.lower()), None)
if not tok_key:
    die(f"khong thay access token: keys={list(js)}", r)
ref_key = C["refresh_field"] if C["refresh_field"] in js else next((k for k in js if "refresh" in k.lower()), None)
found["token_field"] = tok_key
if ref_key:
    found["refresh_field"] = ref_key
token = js[tok_key]
step("token/refresh field", (tok_key, ref_key))

# 3. create
r = api.req("POST", "/diagrams", token, json={"title": "contract probe zq9uniq" + tag, C["type_field"]: "UML"})
if r.status_code not in (200, 201):
    die("tao so do that bai", r)
d = r.json()
if C["id_field"] not in d or C["version_field"] not in d:
    die(f"response tao so do thieu id/version: keys={list(d)}", r)
did, ver = d[C["id_field"]], d[C["version_field"]]
step("create", f"id={did} version={ver}")

# 4. update: body day du (title, data, version, diagramType, isPublic)
data = api.diagram_data(random.Random(1), 5)
r = api.req("PUT", f"/diagrams/{did}", token, json=api.update_body("contract probe zq9uniq", data, ver))
if r.status_code != 200:
    die("PUT /diagrams/{id} voi body day du that bai (sua api.update_body / update_extra)", r)
nv = r.json()[C["version_field"]]
if nv != ver + 1:
    print(f"! version sau PUT = {nv}, ky vong {ver + 1}")
ver = nv
step("update", f"version {ver - 1} -> {ver}")

# 5. public field co hieu luc (khach xem duoc sau khi bat)
r = api.req("PUT", f"/diagrams/{did}", token, json=api.update_body("contract probe zq9uniq", data, ver, public=True))
if r.status_code == 200 and api.req("GET", f"/diagrams/{did}").status_code == 200:
    ver = r.json()[C["version_field"]]
    found["public_field"] = C["public_field"]
    step("public_field", C["public_field"])
    r = api.req("PUT", f"/diagrams/{did}", token, json=api.update_body("contract probe zq9uniq", data, ver, public=False))
    ver = r.json()[C["version_field"]]
else:
    die("bat cong khai khong co hieu luc (khach van khong xem duoc)", r)

# 6. version snapshot
vb, r = first_ok([C["version_body"], {"note": "bench"}, {"description": "bench"}, {}],
                 lambda b: api.req("POST", f"/diagrams/{did}/versions", token, json=b))
if vb is None:
    die("POST versions that bai. " + " | ".join(notes[-3:]), r)
vj = r.json()
vid_key = C["version_id_field"] if C["version_id_field"] in vj else next((k for k in vj if "id" in k.lower()), None)
found["version_body"], found["version_id_field"] = vb, vid_key
vid = vj[vid_key]
step("version_body/id", (vb, vid_key))

# 7. restore
r = api.req("POST", f"/diagrams/{did}/versions/{vid}/restore", token)
if r.status_code not in (200, 201, 204):
    die("restore that bai", r)
step("restore", f"HTTP {r.status_code}")

# 8. shares
view_body, r = first_ok([C["share_view_body"], {"role": "VIEW"}, {"permission": "view"}, {"type": "view"}],
                        lambda b: api.req("POST", f"/diagrams/{did}/shares", token, json=b))
if view_body is None:
    die("POST shares that bai. " + " | ".join(notes[-3:]), r)
sj = r.json()
k = next(iter(view_body))
edit_body = {k: view_body[k].replace("view", "edit").replace("VIEW", "EDIT")}
st_key = C["share_token_field"] if C["share_token_field"] in sj else \
    next((x for x, v in sj.items() if isinstance(v, str) and len(v) >= 16 and "id" not in x.lower() and "url" not in x.lower()), None)
if not st_key:
    die(f"khong thay token trong response share: keys={list(sj)}", r)
r2 = api.req("POST", f"/diagrams/{did}/shares", token, json=edit_body)
if r2.status_code not in (200, 201):
    die(f"tao link edit that bai voi {edit_body}", r2)
found.update(share_view_body=view_body, share_edit_body=edit_body, share_token_field=st_key,
             share_id_field=C["share_id_field"] if C["share_id_field"] in sj else "id")
if api.req("GET", f"/shares/{sj[st_key]}").status_code != 200:
    die("GET /shares/{token} that bai")
step("share bodies/token", (view_body, edit_body, st_key))

# 9. search param: phai loc dung (co ket qua / khong ket qua)
sp = None
for p in [C["search_param"], "title", "q", "search", "name", "keyword"]:
    hit = api.req("GET", "/diagrams", token, params={p: "zq9uniq", "page": 0, "size": 5})
    miss = api.req("GET", "/diagrams", token, params={p: "nomatchxyz123", "page": 0, "size": 5})
    if hit.status_code == 200 and miss.status_code == 200 and len(api.items_of(hit.json())) >= 1 \
            and len(api.items_of(miss.json())) == 0:
        sp = p
        break
if sp is None:
    die("khong tim duoc tham so tim kiem loc dung")
found["search_param"] = sp
step("search_param", sp)

# 10. refresh
if ref_key:
    bk, r = first_ok([C["refresh_body_key"], "refreshToken", "refresh_token", "token"],
                     lambda b: api.req("POST", "/auth/refresh-token", json={b: js[ref_key]}), ok=(200,))
    if bk:
        found["refresh_body_key"] = bk
    step("refresh_body_key", bk or "(that bai)")

OUT.write_text(json.dumps(found, indent=2, ensure_ascii=False))
print(f"\nDa ghi {OUT}")
