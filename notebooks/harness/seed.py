"""Seed du lieu qua API (khong phu thuoc schema).

  python seed.py small --host URL --out manifest.json                 # chi tao SEEDED_USERS tai khoan
  python seed.py large --host URL --out manifest.json --per-user 100  # + so do (tiny: --per-user 5)
  python seed.py hot   --host URL --out manifest_hot.json             # 1 so do + link edit cho S3
Seed xac dinh (random.Random co seed co dinh) => moi phien ban co cung noi dung.
"""
import argparse
import json
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import api
from api import C

ap = argparse.ArgumentParser()
ap.add_argument("kind", choices=["small", "large", "hot"])
ap.add_argument("--host", default=api.HOST)
ap.add_argument("--out", required=True)
ap.add_argument("--users", type=int, default=api.SEEDED_USERS)
ap.add_argument("--per-user", type=int, default=100)
ap.add_argument("--workers", type=int, default=12)
args = ap.parse_args()
api.set_host(args.host)

_local = threading.local()
ADJ = ["Shop", "Library", "Hospital", "School", "Bank", "Hotel", "Airline", "Market", "Garage", "Cinema"]
NOUN = ["ERD", "Schema", "Flow", "Model", "Classes", "Sequence", "Booking", "Orders", "Billing", "Inventory"]


def call(method, path, token=None, **kw):
    s = getattr(_local, "s", None)
    if s is None:
        import requests
        s = _local.s = requests.Session()
    h = {"Authorization": "Bearer " + token} if token else {}
    return s.request(method, api.API + path, headers=h, timeout=60, **kw)


def register_and_login(i):
    r = call("POST", "/auth/register", json=api.register_body(i))
    if r.status_code not in (200, 201, 409):  # 409 = da ton tai (chay lai)
        raise RuntimeError(f"register {i}: HTTP {r.status_code} {r.text[:300]}")
    return api.must(call("POST", "/auth/login", json=api.login_body(i)), f"login {i}", (200,))[C["token_field"]]


def n_nodes(rng):
    x = rng.random()
    if x < 0.70:
        return rng.randint(5, 40)
    if x < 0.95:
        return rng.randint(40, 150)
    return rng.randint(150, 400)


def seed_user(i, per_user):
    tok = register_and_login(i)
    rng = random.Random(1000 + i)
    ids, pub, tokens = [], [], []
    for j in range(per_user):
        title = f"{rng.choice(ADJ)} {rng.choice(NOUN)} {i}-{j}"
        kind = "UML" if j % 2 else "ERD"
        d = api.must(call("POST", "/diagrams", tok, json=api.create_body(title, kind)), "create diagram", (200, 201))
        did, ver = d[C["id_field"]], d[C["version_field"]]
        public = (j % 10) < 3                                   # 30% cong khai
        api.must(call("PUT", f"/diagrams/{did}", tok,
                      json=api.update_body(title, api.diagram_data(rng, n_nodes(rng)), ver, kind, public)),
                 "update diagram", (200,))
        ids.append(did)
        if public:
            pub.append(did)
        if (j % 5) in (0, 1):                                   # 40% co 1-3 phien ban
            for _ in range(rng.randint(1, 3)):
                api.must(call("POST", f"/diagrams/{did}/versions", tok, json=C["version_body"]), "save version", (200, 201))
        if j % 20 == 0:                                         # 5% co link xem
            s = api.must(call("POST", f"/diagrams/{did}/shares", tok, json=C["share_view_body"]), "create share", (200, 201))
            tokens.append(s[C["share_token_field"]])
    return i, ids, pub, tokens


def main():
    t0 = time.time()
    man = {"kind": args.kind, "users": {}, "public_ids": [], "share_tokens": [], "search_terms": ADJ + NOUN, "per_user": 0}
    if args.kind == "small":
        with ThreadPoolExecutor(10) as ex:
            list(ex.map(register_and_login, range(args.users)))
    elif args.kind == "large":
        man["per_user"] = args.per_user
        with ThreadPoolExecutor(args.workers) as ex:
            for i, ids, pub, tokens in ex.map(lambda i: seed_user(i, args.per_user), range(args.users)):
                man["users"][str(i)] = {"diagrams": ids[:60]}
                man["public_ids"] += pub[:10]
                man["share_tokens"] += tokens[:10]
        man["public_ids"] = man["public_ids"][:500]
        man["share_tokens"] = man["share_tokens"][:500]
    else:  # hot
        tok = register_and_login(0)
        d = api.must(call("POST", "/diagrams", tok, json=api.create_body("HOT diagram", "UML")), "create hot", (200, 201))
        did, ver = d[C["id_field"]], d[C["version_field"]]
        api.must(call("PUT", f"/diagrams/{did}", tok,
                      json=api.update_body("HOT diagram", api.diagram_data(random.Random(5), 5), ver, "UML")), "init hot", (200,))
        s = api.must(call("POST", f"/diagrams/{did}/shares", tok, json=C["share_edit_body"]), "hot share", (200, 201))
        man["hot"] = {"id": did, "edit_token": s[C["share_token_field"]], "kind": "UML"}
    man["seed_seconds"] = round(time.time() - t0, 1)
    with open(args.out, "w") as f:
        json.dump(man, f)
    print(f"seed {args.kind} done in {man['seed_seconds']}s -> {args.out}")


if __name__ == "__main__":
    main()
