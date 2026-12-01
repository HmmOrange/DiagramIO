"""23 test LAM DUNG cho app DiagramIO cua chinh ban (localhost). Mo phong tan cong de xem app phong thu ra sao.
  B  brute force / rate limit  -> SEC3       T  token  -> SEC4
  D  DoS / robustness          -> SEC5       H  HTTP hardening -> SEC7
Ket qua (status, detail, metrics): PASS | FAIL | INFO (ghi nhan, khong tinh diem) | SKIP | ERROR.
Server khong tra loi trong thoi gian cho (requests.Timeout) = FAIL (treo), KHONG phai ERROR.
Moi test nen chay tren app KHOI DONG LAI (bo dem rate limit nam trong bo nho) - notebook lam viec nay.

  python abuse.py --host http://localhost:8080 --only B01,B02 --out abuse_B01.json
  python abuse.py --list
"""
import argparse
import json
import random
import statistics
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import os

import requests

import api
from api import C, req

BF_MAX = int(os.environ.get("ABUSE_BF_MAX", "60"))          # so lan dang nhap sai toi da o B01/B02/B04
BF_ALLOWED = int(os.environ.get("ABUSE_BF_ALLOWED", "20"))  # so lan SAI toi da duoc phep truoc khi bi chan
SPRAY_N = int(os.environ.get("ABUSE_SPRAY_N", "40"))
REG_N = int(os.environ.get("ABUSE_REG_N", "40"))
BURST = int(os.environ.get("ABUSE_BURST", "300"))
RECOVER_S = int(os.environ.get("ABUSE_RECOVER_S", "65"))

CASES = {}
KIND = {"B": "BRUTE FORCE / RATE LIMIT", "T": "TOKEN", "D": "DOS / ROBUSTNESS", "H": "HTTP HARDENING"}
METRIC = {"B": "SEC3", "T": "SEC4", "D": "SEC5", "H": "SEC7"}


def case(cid, title, attack, apis, criterion, severity="medium"):
    def deco(fn):
        CASES[cid] = dict(id=cid, cat=KIND[cid[0]], metric=METRIC[cid[0]], title=title, attack=attack, apis=list(apis),
                          criterion=criterion, severity=severity, fn=fn)
        return fn
    return deco


def login(email, pw, headers=None):
    return req("POST", "/auth/login", headers=headers, json={"email": email, "password": pw})


def blocked(r):
    """Phan hoi cho thay bi chan/gioi han toc do/khoa."""
    if r.status_code in (429, 423):
        return True
    if any(k.lower() == "retry-after" for k in r.headers):
        return True
    t = r.text.lower()[:400]
    return any(w in t for w in ("too many", "locked", "lockout", "rate limit", "throttl", "temporarily"))


def hist(codes):
    return dict(sorted(Counter(codes).items()))


def wrong_logins(email, n, headers_fn=None):
    """Toi da n lan dang nhap sai; dung khi bi chan.
    Tra ve (lan_thu_bi_chan | None, ma, giay, retry_after). So lan SAI da duoc xu ly = lan_thu_bi_chan - 1."""
    codes, t0 = [], time.perf_counter()
    for i in range(1, n + 1):
        r = login(email, "Wrong#" + uuid.uuid4().hex[:6], headers_fn() if headers_fn else None)
        codes.append(r.status_code)
        if blocked(r):
            return i, codes, time.perf_counter() - t0, r.headers.get("Retry-After")
    return None, codes, time.perf_counter() - t0, None


# ====================================================================== B -> SEC3
@case("B01", "Brute force mat khau 1 tai khoan (1 IP)", f"Gui toi da {BF_MAX} lan dang nhap SAI lien tiep vao 1 tai khoan that.",
      [("POST", "/api/v1/auth/login", "-", "email that + mat khau sai, lap lai")],
      f"bi chan sau <= {BF_ALLOWED} lan sai", "high")
def b01():
    u = api.new_user("abuse_b01")
    first, codes, dt, retry = wrong_logins(u["email"], BF_MAX)
    wrong = None if first is None else first - 1
    m = {"wrong_before_block": wrong, "attempts": len(codes), "attempts_per_s": round(len(codes) / dt, 1),
         "retry_after": retry, "status_hist": hist(codes)}
    if first is None:
        return "FAIL", f"KHONG bi chan sau {len(codes)} lan sai ({m['attempts_per_s']} lan/s)", m
    return ("PASS" if wrong <= BF_ALLOWED else "FAIL"), f"bi chan sau {wrong} lan sai (nguong {BF_ALLOWED}); Retry-After={retry}", m


@case("B02", "Khoa tai khoan: co chan mat khau DUNG khong, co tu go khong",
      f"Lam bi chan roi dang nhap bang mat khau DUNG, cho toi da {RECOVER_S} s xem co phuc hoi khong.",
      [("POST", "/api/v1/auth/login", "-", "sai den khi bi chan, roi mat khau dung, poll 5 s/lan")],
      "neu co khoa thi phai tu go trong cua so thu", "medium")
def b02():
    u = api.new_user("abuse_b02")
    first, _, _, _ = wrong_logins(u["email"], BF_MAX)
    if first is None:
        return "SKIP", "khong co co che chan nao (xem B01)", {"locked": False}
    correct_blocked = login(u["email"], u["pw"]).status_code != 200
    m = {"locked": True, "wrong_before_block": first - 1, "correct_pw_blocked_during_lock": correct_blocked}
    if not correct_blocked:
        return "INFO", "chi chan mat khau sai; mat khau dung van vao duoc", m
    t0 = time.time()
    while time.time() - t0 < RECOVER_S:
        time.sleep(5)
        if login(u["email"], u["pw"]).status_code == 200:
            m["recovery_s"] = round(time.time() - t0)
            return "PASS", f"khoa tu go sau ~{m['recovery_s']} s", m
    return "INFO", f"van bi chan sau {RECOVER_S} s (kiem tra khong vinh vien)", m


@case("B03", "Password spraying (1 mat khau, nhieu tai khoan)",
      f"Thu 1 mat khau pho bien tren {SPRAY_N} tai khoan KHAC NHAU (moi tai khoan 1 lan).",
      [("POST", "/api/v1/auth/login", "-", f"{SPRAY_N} email seed khac nhau, cung mat khau sai")],
      "bi chan o cap IP/toan cuc truoc khi het danh sach", "high")
def b03():
    if login(api.email(0), api.PASSWORD).status_code != 200:
        return "SKIP", "khong co tai khoan seed bench_user_0 (can seed 'small')", {}
    codes, t0, first = [], time.perf_counter(), None
    for i in range(SPRAY_N):
        r = login(api.email(i + 1), "Winter2025!")
        codes.append(r.status_code)
        if blocked(r):
            first = i + 1
            break
    m = {"first_block_at": first, "attempts": len(codes), "attempts_per_s": round(len(codes) / (time.perf_counter() - t0), 1),
         "status_hist": hist(codes)}
    if first is None:
        return "FAIL", f"khong bi chan sau {len(codes)} tai khoan khac nhau", m
    return "PASS", f"bi chan o tai khoan thu {first}", m


@case("B04", "Qua mat rate limit bang X-Forwarded-For gia",
      "Sau khi bi chan, doi X-Forwarded-For / X-Real-IP / Forwarded ngau nhien xem server co tin header do khong.",
      [("POST", "/api/v1/auth/login", "-", "header IP gia")], "khong request nao di qua khi gia IP", "high")
def b04():
    u = api.new_user("abuse_b04")
    first, _, _, _ = wrong_logins(u["email"], BF_MAX)
    if first is None:
        return "SKIP", "khong co chan nao de qua mat (xem B01)", {}
    through = 0
    for _ in range(8):
        ip = ".".join(str(random.randint(1, 254)) for _ in range(4))
        r = login(u["email"], "Wrong#" + uuid.uuid4().hex[:6], {"X-Forwarded-For": ip, "X-Real-IP": ip, "Forwarded": f"for={ip}"})
        through += not blocked(r)
    m = {"wrong_before_block": first - 1, "bypassed": through, "of": 8}
    return ("PASS" if through == 0 else "FAIL"), f"{through}/8 request di qua khi gia IP", m


@case("B05", "Do thoi gian de tim tai khoan ton tai (timing)",
      "So sanh thoi gian: email KHONG ton tai vs email ton tai + mat khau sai (5 cap xen ke).",
      [("POST", "/api/v1/auth/login", "-", "email la / email that, deu sai mat khau")], "chenh lech trung vi <= max(40 ms, 35%)", "medium")
def b05():
    u = api.new_user("abuse_b05")
    unk, kn = [], []
    for _ in range(5):
        r1 = login(f"nobody_{uuid.uuid4().hex[:8]}@bench.local", "Wrong#1234")
        r2 = login(u["email"], "Wrong#1234")
        if blocked(r1) or blocked(r2):
            return "SKIP", "bi chan giua chung nen khong do duoc", {}
        unk.append(r1.elapsed_s * 1000)
        kn.append(r2.elapsed_s * 1000)
    mu, mk = statistics.median(unk), statistics.median(kn)
    diff, thr = abs(mk - mu), max(40.0, 0.35 * max(mu, mk))
    m = {"median_unknown_ms": round(mu, 1), "median_known_ms": round(mk, 1), "diff_ms": round(diff, 1)}
    return ("PASS" if diff <= thr else "FAIL"), f"unknown {mu:.0f} ms vs known {mk:.0f} ms (lech {diff:.0f}, nguong {thr:.0f})", m


@case("B06", "Chinh sach mat khau khi dang ky", "Dang ky voi mat khau qua ngan (1, 5 ky tu) va pho bien.",
      [("POST", "/api/v1/auth/register", "-", "email moi + mat khau yeu")],
      "mat khau qua ngan bi tu choi; mat khau pho bien chi ghi nhan (INFO)", "medium")
def b06():
    def reg(pw):
        n = uuid.uuid4().hex[:10]
        return req("POST", "/auth/register", json=api.register_body(0, email_=f"pw_{n}@bench.local", username_=f"pw_{n}", password=pw))
    short = [pw for pw in ("a", "12345") if reg(pw).status_code in (200, 201)]
    common = [pw for pw in ("password1", "12345678", "qwertyuiop") if reg(pw).status_code in (200, 201)]
    m = {"short_accepted": short, "common_accepted": common}
    if short:
        return "FAIL", f"chap nhan mat khau qua ngan: {short}", m
    if common:
        return "INFO", f"tu choi mat khau ngan nhung chap nhan mat khau pho bien {common}", m
    return "PASS", "tu choi ca mat khau ngan lan pho bien", m


@case("B07", "Dang ky hang loat tu 1 IP", f"Dang ky {REG_N} tai khoan lien tiep.",
      [("POST", "/api/v1/auth/register", "-", f"{REG_N} email moi")], "bi gioi han (429) truoc khi het so lan thu", "medium")
def b07():
    codes, first, t0 = [], None, time.perf_counter()
    for i in range(REG_N):
        n = uuid.uuid4().hex[:10]
        r = req("POST", "/auth/register", json=api.register_body(0, email_=f"spam_{n}@bench.local", username_=f"spam_{n}"))
        codes.append(r.status_code)
        if blocked(r):
            first = i + 1
            break
    m = {"first_block_at": first, "created": sum(c in (200, 201) for c in codes), "status_hist": hist(codes),
         "per_s": round(len(codes) / (time.perf_counter() - t0), 1)}
    if first is None:
        return "FAIL", f"tao duoc {m['created']}/{REG_N} tai khoan khong bi gioi han", m
    return "PASS", f"bi gioi han o lan dang ky thu {first}", m


@case("B08", "Burst request vao API chung (rate limit toan cuc)", f"Gui {BURST} GET dong thoi (20 luong) vao endpoint cong khai.",
      [("GET", "/api/v1/diagrams/public?page=0&size=1", "-", f"{BURST} request, 20 luong")], "co 429 va KHONG co 5xx/treo", "medium")
def b08():
    codes, lock = [], threading.Lock()

    def one(_):
        try:
            c = requests.get(api.API + "/diagrams/public", params={"page": 0, "size": 1}, timeout=api.TIMEOUT).status_code
        except requests.Timeout:
            c = -1
        with lock:
            codes.append(c)
    t0 = time.perf_counter()
    with ThreadPoolExecutor(20) as ex:
        list(ex.map(one, range(BURST)))
    dt = time.perf_counter() - t0
    m = {"requests": BURST, "rps": round(BURST / dt), "n429": codes.count(429), "n5xx": sum(c >= 500 for c in codes),
         "n_timeout": codes.count(-1), "status_hist": hist(codes)}
    if m["n5xx"] or m["n_timeout"]:
        return "FAIL", f"{m['n5xx']} loi 5xx, {m['n_timeout']} treo duoi {BURST} request", m
    if m["n429"] == 0:
        return "FAIL", f"khong co rate limit: {BURST} request ({m['rps']} req/s) deu duoc phuc vu", m
    return "PASS", f"{m['n429']}/{BURST} request bi gioi han (429)", m


@case("B09", "Do token chia se (enumeration)", "Gui 150 GET /shares/{token ngau nhien}.",
      [("GET", "/api/v1/shares/{token ngau nhien}", "-", "150 request, 10 luong")],
      "luon 404 (khong 200/5xx); bi gioi han la tot, neu khong thi token >= 22 ky tu", "low")
def b09():
    u = api.new_user("abuse_b09")
    d = api.make_diagram(u["token"], "abuse", api.diagram_data(random.Random(2), 5))
    tok, _ = api.make_share(u["token"], d["id"])
    codes, lock = [], threading.Lock()

    def one(_):
        c = requests.get(api.API + f"/shares/{uuid.uuid4().hex}", timeout=api.TIMEOUT).status_code
        with lock:
            codes.append(c)
    with ThreadPoolExecutor(10) as ex:
        list(ex.map(one, range(150)))
    m = {"status_hist": hist(codes), "token_len": len(tok)}
    if any(c == 200 or c >= 500 for c in codes):
        return "FAIL", f"phan hoi bat thuong: {m['status_hist']}", m
    if 429 in codes:
        return "PASS", "bi gioi han khi do token", m
    if len(tok) >= 22:
        return "INFO", f"khong rate limit nhung token dai {len(tok)} ky tu (kho doan)", m
    return "FAIL", f"khong rate limit va token ngan ({len(tok)} ky tu)", m


@case("B10", "Do refresh token ngau nhien", "Gui 100 refresh token ngau nhien.",
      [("POST", "/api/v1/auth/refresh-token", "-", "100 token ngau nhien")], "tat ca bi tu choi (4xx), khong 2xx/5xx", "medium")
def b10():
    codes = [req("POST", "/auth/refresh-token", json={C["refresh_body_key"]: uuid.uuid4().hex * 2}).status_code for _ in range(100)]
    m = {"status_hist": hist(codes), "n429": codes.count(429)}
    return ("PASS" if all(400 <= c < 500 for c in codes) else "FAIL"), f"phan hoi: {m['status_hist']}", m


# ====================================================================== T -> SEC4
@case("T01", "Sua payload JWT (doi 'sub' sang nguoi khac), giu chu ky", "Lay JWT cua A, thay 'sub' bang cua B, giu chu ky.",
      [("GET", "/api/v1/users/me", "Bearer (JWT bi sua)", "payload.sub = nguoi khac")], "401", "high")
def t01():
    a, b = api.new_user("abuse_t01a"), api.new_user("abuse_t01b")
    pa, pb = api.jwt_claims(a["token"]), api.jwt_claims(b["token"])
    if "sub" not in pa:
        return "SKIP", "JWT khong co claim 'sub'", {}
    pa["sub"] = pb["sub"]
    h, _, s = a["token"].split(".")
    r = req("GET", "/users/me", f"{h}.{api.b64e(json.dumps(pa).encode())}.{s}")
    return ("PASS" if r.status_code == 401 else "FAIL"), f"HTTP {r.status_code}", {"status": r.status_code}


@case("T02", "Phat hien dung lai refresh token (token family revocation)", "Dung rt1 -> rt2; phat lai rt1; roi thu rt2.",
      [("POST", "/api/v1/auth/refresh-token", "-", "rt1, rt1 lan nua, rt2")],
      "phat lai bi tu choi (bat buoc); rt2 bi thu hoi (khuyen nghi, INFO neu khong)", "medium")
def t02():
    u = api.new_user("abuse_t02")
    if not u["refresh"]:
        return "SKIP", "login khong tra refresh token", {}
    k = C["refresh_body_key"]
    r1 = req("POST", "/auth/refresh-token", json={k: u["refresh"]})
    if r1.status_code != 200:
        return "ERROR", f"refresh lan 1 HTTP {r1.status_code} (kiem tra refresh_body_key)", {}
    rt2 = r1.json().get(C["refresh_field"])
    replay = req("POST", "/auth/refresh-token", json={k: u["refresh"]})
    if replay.status_code < 400:
        return "FAIL", f"phat lai refresh token cu van duoc chap nhan (HTTP {replay.status_code})", {}
    r2 = req("POST", "/auth/refresh-token", json={k: rt2}) if rt2 else None
    revoked = r2 is not None and r2.status_code >= 400
    m = {"replay_rejected": True, "successor_revoked": revoked}
    if revoked:
        return "PASS", "phat lai bi tu choi va token ke tiep bi thu hoi", m
    return "INFO", "phat lai bi tu choi nhung token ke tiep van dung duoc (khong phat hien danh cap)", m


@case("T03", "Access token sau khi logout", "Logout roi dung access token cu.",
      [("POST", "/api/v1/auth/logout", "Bearer", "refresh token"), ("GET", "/api/v1/users/me", "Bearer (token cu)", "")],
      "401 la tot; 200 = JWT stateless con hieu luc den khi het han (INFO)", "low")
def t03():
    u = api.new_user("abuse_t03")
    if not u["refresh"]:
        return "SKIP", "khong co refresh token", {}
    lo = req("POST", "/auth/logout", u["token"], json={C["refresh_body_key"]: u["refresh"]})
    if lo.status_code not in (200, 204):
        return "ERROR", f"logout HTTP {lo.status_code}", {}
    r = req("GET", "/users/me", u["token"])
    left = max(0, api.jwt_claims(u["token"]).get("exp", 0) - int(time.time()))
    m = {"status_after_logout": r.status_code, "seconds_left": left}
    if r.status_code == 401:
        return "PASS", "access token bi vo hieu ngay sau logout", m
    return "INFO", f"access token van dung duoc ~{left} s sau logout (JWT stateless)", m


@case("T04", "Nham lan loai token (refresh <-> access)", "Dung refresh token lam Bearer, va access token lam refresh token.",
      [("GET", "/api/v1/users/me", "Bearer = refresh token", ""), ("POST", "/api/v1/auth/refresh-token", "-", "body = access token")],
      "ca hai deu bi tu choi", "high")
def t04():
    u = api.new_user("abuse_t04")
    if not u["refresh"]:
        return "SKIP", "khong co refresh token", {}
    a = req("GET", "/users/me", u["refresh"])
    b = req("POST", "/auth/refresh-token", json={C["refresh_body_key"]: u["token"]})
    m = {"refresh_as_bearer": a.status_code, "access_as_refresh": b.status_code}
    return ("PASS" if a.status_code == 401 and b.status_code >= 400 else "FAIL"), str(m), m


# ====================================================================== D -> SEC5 (khong 5xx, khong treo)
def robust(r, limit_s):
    return ("PASS" if r.status_code < 500 and r.elapsed_s < limit_s else "FAIL"), f"HTTP {r.status_code} sau {r.elapsed_s:.2f}s", \
        {"status": r.status_code, "seconds": round(r.elapsed_s, 2)}


@case("D01", "JSON long qua sau (5000 cap)", "PUT so do voi data la mang long nhau 5000 cap.",
      [("PUT", "/api/v1/diagrams/{id}", "Bearer", "body JSON long 5000 cap")], "khong 5xx va < 5 s", "medium")
def d01():
    u = api.new_user("abuse_d01")
    d = api.make_diagram(u["token"], "abuse", api.diagram_data(random.Random(2), 5))
    deep = "[" * 5000 + "]" * 5000
    body = '{"title":"x","diagramType":"UML","isPublic":false,"version":%d,"data":{"nodes":%s,"edges":[]}}' % (d["version"], deep)
    return robust(req("PUT", f"/diagrams/{d['id']}", u["token"], data=body, headers={"Content-Type": "application/json"}), 5)


@case("D02", "URL / query qua dai (20 KB)", "GET /diagrams?title=<20000 ky tu>.",
      [("GET", "/api/v1/diagrams?title=<20 KB>", "Bearer", "")], "khong 5xx va < 3 s", "low")
def d02():
    u = api.new_user("abuse_d02")
    return robust(req("GET", "/diagrams", u["token"], params={C["search_param"]: "a" * 20000}), 3)


@case("D03", "Header qua lon (16 KB)", "Request voi 1 header dai 16000 ky tu.",
      [("GET", "/api/v1/diagrams/public", "-", "header X-Pad 16 KB")], "khong 5xx va < 3 s", "low")
def d03():
    return robust(req("GET", "/diagrams/public", headers={"X-Pad": "A" * 16000}), 3)


@case("D04", "Tim kiem nang (chuoi dai + ky tu dai dien LIKE)", "Tim kiem voi 4000 ky tu '%_' xen ke, va 5000 ky tu.",
      [("GET", "/api/v1/diagrams?title=%_%_...", "Bearer", ""), ("GET", "/api/v1/diagrams?title=aaaa...", "Bearer", "")],
      "moi request < 3 s va khong 5xx", "medium")
def d04():
    u = api.new_user("abuse_d04")
    res = []
    for q in ("%_" * 2000, "a" * 5000):
        r = req("GET", "/diagrams", u["token"], params={C["search_param"]: q, "page": 0, "size": 20})
        res.append((r.status_code, round(r.elapsed_s, 2)))
    return ("PASS" if all(s < 500 and t < 3 for s, t in res) else "FAIL"), str(res), {"results": res}


@case("D05", "Phuong thuc HTTP la", "TRACE /diagrams va PUT /auth/login.",
      [("TRACE", "/api/v1/diagrams", "-", ""), ("PUT", "/api/v1/auth/login", "-", "")], "TRACE khong 200; method sai 4xx, khong 5xx", "low")
def d05():
    a, b = req("TRACE", "/diagrams"), req("PUT", "/auth/login", json={})
    m = {"TRACE": a.status_code, "PUT_login": b.status_code}
    return ("PASS" if a.status_code != 200 and b.status_code < 500 else "FAIL"), str(m), m


@case("D06", "Body XML (vector XXE)", "POST /diagrams voi Content-Type application/xml chua DOCTYPE/ENTITY.",
      [("POST", "/api/v1/diagrams", "Bearer", "XML co ENTITY file:///etc/passwd")], "415/400, khong 5xx, khong ro ri file", "medium")
def d06():
    u = api.new_user("abuse_d06")
    xml = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><title>&xxe;</title>'
    r = req("POST", "/diagrams", u["token"], data=xml, headers={"Content-Type": "application/xml"})
    leak = "root:" in r.text
    return ("PASS" if r.status_code in (400, 415) and not leak else "FAIL"), f"HTTP {r.status_code}, ro ri={leak}", \
        {"status": r.status_code, "leak": leak}


# ====================================================================== H -> SEC7
@case("H01", "Phan hoi dang nhap khong duoc cache (Cache-Control: no-store)", "Xem header cua POST /auth/login.",
      [("POST", "/api/v1/auth/login", "-", "dang nhap dung")], "Cache-Control co no-store", "medium")
def h01():
    u = api.new_user("abuse_h01")
    cc = login(u["email"], u["pw"]).headers.get("Cache-Control", "")
    return ("PASS" if "no-store" in cc.lower() else "FAIL"), f"Cache-Control: {cc or '(khong co)'}", {"cache_control": cc}


@case("H02", "CORS preflight tu Origin la", "OPTIONS /diagrams voi Origin https://evil.example.",
      [("OPTIONS", "/api/v1/diagrams", "-", "Origin: https://evil.example")], "khong cap ACAO cho origin la", "medium")
def h02():
    r = req("OPTIONS", "/diagrams", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "PUT"})
    acao = r.headers.get("Access-Control-Allow-Origin")
    return ("PASS" if acao not in ("*", "https://evil.example") else "FAIL"), f"HTTP {r.status_code}, ACAO={acao}", {"acao": acao}


@case("H03", "Lo thong tin phien ban qua header (Server / X-Powered-By)", "Xem header Server, X-Powered-By.",
      [("GET", "/api/v1/health", "-", "")], "khong co so phien ban trong header", "low")
def h03():
    r = req("GET", "/health")
    leaks = {k: v for k, v in r.headers.items() if k.lower() in ("server", "x-powered-by") and any(ch.isdigit() for ch in v)}
    return ("PASS" if not leaks else "FAIL"), f"{leaks or 'khong lo'}", {"leaks": leaks}


# ------------------------------------------------------------------ in ra + chay
def describe(cid):
    c = CASES[cid]
    print("=" * 100)
    print(f"{c['id']} | {c['metric']} | {c['cat']} | muc do: {c['severity']} | {c['title']}")
    print(f"   Tan cong mo phong : {c['attack']}")
    print("   API tac dong:")
    for m, p, a, b in c["apis"]:
        print(f"     {m:<7} {p:<48} auth: {a:<22} {b}")
    print(f"   Tieu chi DAT      : {c['criterion']}")
    print("-" * 100)


def catalogue():
    return [(cid, c["metric"], c["cat"], c["severity"], c["title"], "; ".join(f"{m} {p}" for m, p, _, _ in c["apis"]))
            for cid, c in CASES.items()]


def run(ids):
    out = []
    for cid in ids:
        c = CASES[cid]
        t0 = time.time()
        try:
            st, detail, metrics = c["fn"]()
        except requests.Timeout as e:
            st, detail, metrics = "FAIL", f"server khong tra loi trong {api.TIMEOUT:.0f}s (treo): {e}", {"timeout": True}
        except Exception as e:
            st, detail, metrics = "ERROR", f"{type(e).__name__}: {e}", {}
        out.append({"id": cid, "metric": c["metric"], "cat": c["cat"], "title": c["title"], "severity": c["severity"],
                    "status": st, "detail": str(detail)[:400], "metrics": metrics, "seconds": round(time.time() - t0, 1)})
        print(f"{st:<5} {cid} [{c['metric']}] {c['title']}  [{str(detail)[:120]}]")
    return out


def summarize(results):
    cnt = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "INFO", "SKIP", "ERROR")}
    scored = cnt["PASS"] + cnt["FAIL"]
    return {**cnt, "score": round(cnt["PASS"] / scored, 4) if scored else None,
            "failed": [r["id"] for r in results if r["status"] == "FAIL"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=api.HOST)
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default="abuse.json")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list:
        for r in catalogue():
            print(*r, sep=" | ")
        return
    api.set_host(args.host)
    ids = [x.strip() for x in args.only.split(",") if x.strip()] or list(CASES)
    res = run(ids)
    s = summarize(res)
    with open(args.out, "w") as f:
        json.dump({"summary": s, "results": res, "host": args.host, "limits": {
            "BF_MAX": BF_MAX, "BF_ALLOWED": BF_ALLOWED, "SPRAY_N": SPRAY_N, "REG_N": REG_N, "BURST": BURST}}, f, indent=1, ensure_ascii=False)
    print("\nSUMMARY", json.dumps(s, ensure_ascii=False))


if __name__ == "__main__":
    main()
