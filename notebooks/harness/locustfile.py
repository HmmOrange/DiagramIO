"""Kich ban Locust. Chon lop tren dong lenh: CoreUser | ReadUser | HotUser | CaseUser.

CoreUser : chuoi 5 buoc baseline (tao -> sua+snapshot -> khoi phuc -> tao link -> mo link)  => P1-P5, R1-R6, S1.
ReadUser : doc nhieu (get/list/search/public/share) + it ghi, tren seed tiny/large          => S2.
HotUser  : nhieu nguoi cung sua MOT so do qua link edit                                   => S3.
CaseUser : 1 case trong cases.py (BENCH_CASE=<id>)                                          => chan doan.

Dang nhap cua CoreUser/ReadUser dung requests thuong (khong qua self.client) nen KHONG BAO GIO lot vao
so lieu Locust: dong Aggregated chi gom request nghiep vu (P1 "loai dong login" dung cho ca P2-P4, R3).
"""
import itertools
import json
import os
import random
import subprocess

from locust import HttpUser, SequentialTaskSet, TaskSet, between, events, task
from locust.exception import StopUser

import api
import cases
from api import C, mark

WAIT_MIN = float(os.environ.get("BENCH_WAIT_MIN", "0.01"))
WAIT_MAX = float(os.environ.get("BENCH_WAIT_MAX", "0.04"))
MANIFEST = os.environ.get("BENCH_MANIFEST", "")
M = json.load(open(MANIFEST)) if MANIFEST and os.path.exists(MANIFEST) else {}
_next_user = itertools.count()
DATA20 = api.diagram_data(random.Random(7), 20)
DATA5 = api.diagram_data(random.Random(8), 5)


def _pg_reset(*args, **kwargs):
    """R2: reset pg_stat_statements dung luc het ramp-up (cung luc --reset-stats)."""
    if os.environ.get("BENCH_PG_RESET") != "1":
        return
    try:
        subprocess.run(["psql", "-h", os.environ.get("BENCH_PG_HOST", "localhost"),
                        "-U", os.environ.get("BENCH_PG_USER", "postgres"),
                        "-d", os.environ.get("BENCH_PG_DB", "diagramio"),
                        "-qAtc", "select pg_stat_statements_reset()"], timeout=15, capture_output=True)
    except Exception:
        pass


_hook = getattr(events, "spawning_complete", None) or getattr(events, "reset_stats", None)
if _hook is not None:
    _hook.add_listener(_pg_reset)


def login_headers(user, idx):
    """Dang nhap NGOAI so do (requests thuong). Loi dang nhap => dung user (khong do sai)."""
    try:
        api.set_host(user.host)
        tok, _ = api.login_token(idx)
    except Exception as e:
        print("LOGIN FAILED:", e, flush=True)
        raise StopUser()
    return {"Authorization": "Bearer " + tok}


# ----------------------------------------------------------------------------- core
class CoreFlow(SequentialTaskSet):
    def on_start(self):
        self.h = self.user.h
        self.did = self.vid = self.tok = None
        self.ver = 0
        self.n = 0

    @task
    def s1_create(self):
        self.did = self.vid = self.tok = None
        self.n += 1
        self.title = f"bench-{self.user.idx}-{self.n}"
        self.kind = "UML" if self.n % 2 else "ERD"
        with self.client.post("/api/v1/diagrams", json=api.create_body(self.title, self.kind), headers=self.h,
                              name="/api/v1/diagrams", catch_response=True) as r:
            js = mark(r, (200, 201), (C["id_field"], C["version_field"]))
        if js is not None:
            self.did, self.ver = js[C["id_field"]], js[C["version_field"]]

    @task
    def s2_update(self):
        if not self.did:
            return
        with self.client.put(f"/api/v1/diagrams/{self.did}", json=api.update_body(self.title, DATA20, self.ver, self.kind),
                             headers=self.h, name="/api/v1/diagrams/[id]", catch_response=True) as r:
            js = mark(r, (200,), (C["version_field"],))
        if js is None:
            self.did = None
        else:
            self.ver = js[C["version_field"]]

    @task
    def s3_snapshot(self):
        if not self.did:
            return
        with self.client.post(f"/api/v1/diagrams/{self.did}/versions", json=C["version_body"], headers=self.h,
                              name="/api/v1/diagrams/[id]/versions", catch_response=True) as r:
            js = mark(r, (200, 201), (C["version_id_field"],))
        if js is None:
            self.did = None
        else:
            self.vid = js[C["version_id_field"]]

    @task
    def s4_restore(self):
        if not self.did:
            return
        with self.client.post(f"/api/v1/diagrams/{self.did}/versions/{self.vid}/restore", headers=self.h,
                              name="/api/v1/diagrams/[id]/versions/[version_id]/restore", catch_response=True) as r:
            js = mark(r, (200, 201, 204), (C["version_field"],))
        if js is None:
            self.did = None

    @task
    def s5_share(self):
        if not self.did:
            return
        with self.client.post(f"/api/v1/diagrams/{self.did}/shares", json=C["share_view_body"], headers=self.h,
                              name="/api/v1/diagrams/[id]/shares", catch_response=True) as r:
            js = mark(r, (200, 201), (C["share_token_field"],))
        self.tok = js[C["share_token_field"]] if js is not None else None

    @task
    def s6_open_share(self):
        if not self.tok:
            return
        with self.client.get(f"/api/v1/shares/{self.tok}", name="/api/v1/shares/[token]", catch_response=True) as r:
            mark(r, (200,), ("data",))


class CoreUser(HttpUser):
    wait_time = between(WAIT_MIN, WAIT_MAX)
    tasks = [CoreFlow]

    def on_start(self):
        self.idx = next(_next_user) % api.SEEDED_USERS
        self.h = login_headers(self, self.idx)


# ----------------------------------------------------------------------------- readheavy
class ReadTasks(TaskSet):
    def on_start(self):
        self.h = self.user.h
        u = M.get("users", {}).get(str(self.user.idx), {})
        self.own = list(u.get("diagrams", []))
        if not self.own:  # khong co manifest: lay tu API, ngoai so do
            try:
                js = api.req("GET", "/diagrams", headers=self.h, params={**C["list_params"], "size": 50}).json()
                self.own = [d[C["id_field"]] for d in api.items_of(js)]
            except Exception:
                self.own = []
        self.public = M.get("public_ids", [])
        self.tokens = M.get("share_tokens", [])
        self.terms = M.get("search_terms", ["Shop", "Library", "Model"])

    @task(40)
    def get_own(self):
        if self.own:
            with self.client.get(f"/api/v1/diagrams/{random.choice(self.own)}", headers=self.h, name="/api/v1/diagrams/[id]",
                                 catch_response=True) as r:
                mark(r, (200,), ("data",))

    @task(15)
    def list_own(self):
        p = {**C["list_params"], "page": random.randint(0, 3)}
        with self.client.get("/api/v1/diagrams", params=p, headers=self.h, name="/api/v1/diagrams?list", catch_response=True) as r:
            mark(r, (200,), ("content",))

    @task(10)
    def search_own(self):
        p = {**C["list_params"], C["search_param"]: random.choice(self.terms)}
        with self.client.get("/api/v1/diagrams", params=p, headers=self.h, name="/api/v1/diagrams?search", catch_response=True) as r:
            mark(r, (200,), ("content",))

    @task(15)
    def list_public(self):
        p = {**C["list_params"], "page": random.randint(0, 5)}
        with self.client.get("/api/v1/diagrams/public", params=p, name="/api/v1/diagrams/public", catch_response=True) as r:
            mark(r, (200,), ("content",))

    @task(8)
    def get_public(self):
        if self.public:
            with self.client.get(f"/api/v1/diagrams/{random.choice(self.public)}", name="/api/v1/diagrams/[id] (public)",
                                 catch_response=True) as r:
                mark(r, (200,), ("data",))

    @task(8)
    def open_share(self):
        if self.tokens:
            with self.client.get(f"/api/v1/shares/{random.choice(self.tokens)}", name="/api/v1/shares/[token]",
                                 catch_response=True) as r:
                mark(r, (200,), ("data",))

    @task(4)
    def versions(self):
        if self.own:
            with self.client.get(f"/api/v1/diagrams/{random.choice(self.own)}/versions", headers=self.h,
                                 name="/api/v1/diagrams/[id]/versions", catch_response=True) as r:
                mark(r, (200,), ("_list",))

    @task(5)
    def edit(self):
        """GET roi PUT GIU NGUYEN diagramType + isPublic (thieu isPublic => so do cong khai bi go => get_public loi)."""
        if not self.own:
            return
        did = random.choice(self.own)
        with self.client.get(f"/api/v1/diagrams/{did}", headers=self.h, name="/api/v1/diagrams/[id]", catch_response=True) as r:
            js = mark(r, (200,), (C["version_field"],))
        if js is None:
            return
        body = api.update_body(js.get("title", "t"), DATA5, js[C["version_field"]],
                               js.get(C["type_field"], "UML"), js.get(C["public_field"], False))
        with self.client.put(f"/api/v1/diagrams/{did}", json=body, headers=self.h, name="/api/v1/diagrams/[id] (put)",
                             catch_response=True) as r:
            # 409 hop le: 2 VU cung user co the sua cung so do
            mark(r, (200, 409))


class ReadUser(HttpUser):
    wait_time = between(WAIT_MIN, WAIT_MAX)
    tasks = [ReadTasks]

    def on_start(self):
        self.idx = next(_next_user) % api.SEEDED_USERS
        self.h = login_headers(self, self.idx)


# ----------------------------------------------------------------------------- hot (S3)
class HotUser(HttpUser):
    """Tat ca VU cung sua 1 so do qua link edit. 409 la ket qua dung (khong tinh loi).
    Su kien dem (request_type=HOT): put_ok, put_conflict, put_stale_accepted.
    put_stale_accepted = PUT 200 nhung version tra ve != version gui + 1  => server da chap nhan ghi de
    (cap nhat bi mat) ma cong thuc (after-before)-ok khong thay duoc khi server tang version nguyen tu."""
    wait_time = between(WAIT_MIN, WAIT_MAX)

    def on_start(self):
        hot = M["hot"]
        self.did = hot["id"]
        self.h = {"X-Share-Token": hot["edit_token"]}
        self.ver = None
        self.kind = hot.get("kind", "UML")

    def _event(self, name):
        events.request.fire(request_type="HOT", name=name, response_time=0, response_length=0,
                            response=None, context={}, exception=None)

    @task
    def edit(self):
        url = f"/api/v1/diagrams/{self.did}"
        if self.ver is None:
            with self.client.get(url, headers=self.h, name="/api/v1/diagrams/[hot] (get)", catch_response=True) as r:
                js = mark(r, (200,), (C["version_field"],))
            if js is None:
                return
            self.ver = js[C["version_field"]]
        sent = self.ver
        with self.client.put(url, json=api.update_body("hot", DATA5, sent, self.kind), headers=self.h,
                             name="/api/v1/diagrams/[hot] (put)", catch_response=True) as r:
            if r.status_code == 200:
                try:
                    got = r.json()[C["version_field"]]
                except Exception:
                    r.failure("200 nhung khong doc duoc version")
                    self.ver = None
                    return
                r.success()
                self._event("put_ok")
                if got != sent + 1:
                    self._event("put_stale_accepted")
                self.ver = got
            elif r.status_code == 409:
                r.success()
                self._event("put_conflict")
                self.ver = None
            else:
                r.failure(f"HTTP {r.status_code} {r.text[:100]}")
                self.ver = None


# ----------------------------------------------------------------------------- tung case
class CaseUser(HttpUser):
    """Chay 1 case: BENCH_CASE=<id>. Chuan bi bang requests thuong (khong tinh vao so do)."""
    wait_time = between(WAIT_MIN, WAIT_MAX)

    def on_start(self):
        self.case = cases.CASES[cases.CASE]
        self.idx = next(_next_user) % api.SEEDED_USERS
        self.tok, self.h = None, {}
        try:
            api.set_host(self.host)
            if self.case["login"]:
                self.tok, _ = api.login_token(self.idx)
                self.h = {"Authorization": "Bearer " + self.tok}
            self.ctx = self.case["setup"](self) if self.case["setup"] else {}
        except Exception as e:
            print("CASE PREP FAILED:", e, flush=True)
            raise StopUser()

    @task
    def do_case(self):
        self.case["step"](self)
