"""Phép đo phía client cho notebook triển khai."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import gzip
import math
import secrets
import threading
import time
import requests


def cors(url, allowed="http://127.0.0.1:4173"):
    """Kiểm cả status và header qua gateway, không gửi token trong preflight."""
    cases = [
        ("login", allowed, "POST", "authorization,content-type", 200),
        ("share", allowed, "GET", "x-share-token,if-none-match", 200),
        ("origin", "https://unknown.invalid", "POST", "content-type", 403),
        ("header", allowed, "POST", "x-custom", 403),
        ("method", allowed, "TRACE", "content-type", 403),
    ]
    results = {}
    for name, origin, method, headers, expected in cases:
        r = requests.options(url + "/api/v1/diagrams", headers={
            "Origin": origin, "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers}, timeout=5, allow_redirects=False)
        assert r.status_code == expected, (name, r.status_code)
        if expected == 200:
            assert r.headers["Access-Control-Allow-Origin"] == origin
            assert method in r.headers["Access-Control-Allow-Methods"].split(",")
            returned = r.headers["Access-Control-Allow-Headers"].lower().replace(" ", "").split(",")
            assert set(headers.split(",")) <= set(returned)
            assert "Access-Control-Allow-Credentials" not in r.headers
        else:
            assert "Access-Control-Allow-Origin" not in r.headers
        results[name] = r.status_code
    r = requests.get(url + "/api/v1/health", headers={"Origin": url}, timeout=5)
    assert r.status_code == 200 and "Access-Control-Allow-Origin" not in r.headers
    results["same_origin"] = r.status_code
    return results


def diagram(url, nodes=32, check_gzip=False):
    """Chỉ dùng với DB tạm. Các replica đọc cùng một sơ đồ public."""
    api = url + "/api/v1"
    name = "lab" + secrets.token_hex(6)
    account = {"email": name + "@example.com", "password": secrets.token_urlsafe(18)}
    with requests.Session() as client:
        client.post(api + "/auth/register", json=dict(account, username=name), timeout=10).raise_for_status()
        login = client.post(api + "/auth/login", json=account, timeout=10)
        login.raise_for_status()
        if check_gzip:
            assert "Content-Encoding" not in login.headers
        client.headers["Authorization"] = "Bearer " + login.json()["accessToken"]
        body = {"title": "Replica test", "diagramType": "UML"}
        created = client.post(api + "/diagrams", json=body, timeout=10)
        created.raise_for_status()
        endpoint = api + "/diagrams/" + created.json()["id"]
        data = {"nodes": [{"id": str(i), "label": f"Customer {i}", "type": "entity",
                           "x": i % 50, "y": i // 50} for i in range(nodes)], "edges": []}
        saved = client.put(endpoint, json=dict(body, isPublic=True, data=data, version=created.json()["version"]),
                           timeout=15)
        saved.raise_for_status()
        if check_gzip:
            assert saved.headers["Content-Encoding"] == "gzip"
            check_versions(client, endpoint, api)
    return endpoint


def load(endpoint, seconds=5, change=None, clients=4, retry_disconnect=False):
    """Đo theo đồng hồ monotonic, bao gồm thời gian thay đổi topology và chờ request cuối."""
    done = threading.Event()
    start = threading.Barrier(clients + 1, timeout=20)

    def worker():
        times, codes = [], Counter()
        retries = 0
        with requests.Session() as client:
            client.headers["Accept-Encoding"] = "identity"
            start.wait()
            while not done.is_set():
                before = time.perf_counter()
                try:
                    try:
                        r = client.get(endpoint, timeout=6, allow_redirects=False)
                    except requests.ConnectionError:
                        if not retry_disconnect:
                            raise
                        # GET only. An idle keep-alive socket may close during Nginx reload.
                        retries += 1
                        r = client.get(endpoint, timeout=6, allow_redirects=False)
                    codes[str(r.status_code)] += 1
                except requests.RequestException as exc:
                    codes["network_" + type(exc).__name__] += 1
                times.append((time.perf_counter() - before) * 1000)
        return times, codes, retries

    with ThreadPoolExecutor(clients) as pool:
        workers = [pool.submit(worker) for _ in range(clients)]
        started = time.perf_counter()
        start.wait()
        try:
            time.sleep(seconds / 2)
            if change:
                change()
            time.sleep(seconds / 2)
        finally:
            done.set()
    elapsed = time.perf_counter() - started
    times, codes = [], Counter()
    retries = 0
    for worker_result in workers:
        part, counts, retried = worker_result.result()
        retries += retried
        times.extend(part)
        codes.update(counts)
    times.sort()
    return dict(clients=clients, seconds=round(elapsed, 2), statuses=dict(codes), connection_retries=retries,
                rps=round(codes["200"] / elapsed, 1), p95_ms=round(times[math.ceil(.95 * len(times)) - 1], 2),
                pct_5xx=round(100 * sum(c for k, c in codes.items() if k.startswith("5")) / len(times), 3))


def replicas(lab):
    endpoint = diagram(lab.url)
    hits = lab.dir / "logs/hits.log"
    rows = []
    for count in (1, 2, 3):
        if count > 1:
            lab.add()
            lab.route(list(lab.apps))
        load(endpoint, seconds=2)
        offset = hits.stat().st_size
        row = load(endpoint)
        with hits.open("rb") as f:
            f.seek(offset)
            lines = f.read().decode().splitlines()
        row["distribution"] = [sum(line.startswith(f"127.0.0.1:{p} 200") for line in lines) for p in lab.apps]
        assert all(row["distribution"]) and set(row["statuses"]) == {"200"}, row
        print(count, row, flush=True)
        rows.append(row)
    victim = secrets.choice(list(lab.apps))
    failover = load(endpoint, seconds=8, change=lambda: lab.stop(victim, abrupt=True))
    requests.get(endpoint, timeout=6).raise_for_status()
    lab.record("ADR-001", scale=rows, failover=failover)


def check_versions(client, endpoint, api):
    versions = endpoint + "/versions"
    snap = client.post(versions, json={"note": "compression"}, timeout=10)
    snap.raise_for_status()
    item = versions + "/" + snap.json()["id"]
    share = client.post(endpoint + "/shares", json={"role": "view"}, timeout=10)
    share.raise_for_status()
    assert snap.status_code == 201 and "Content-Encoding" not in snap.headers
    for r in (client.get(item, timeout=10), client.post(item + "/restore", timeout=10),
              client.get(api + "/shares/" + share.json()["shareToken"], timeout=10)):
        assert r.ok and r.headers.get("Content-Encoding") == "gzip", (r.status_code, len(r.content))
    for path in (versions, api + "/diagrams/public", endpoint + "/shares"):
        r = client.get(path, timeout=10)
        r.raise_for_status()
        assert "Content-Encoding" not in r.headers


def compression(lab, requests_per_mode=120):
    import psutil

    master = psutil.Process(lab.proxy.pid)

    def cpu():
        processes = [master, *master.children(recursive=True)]
        return sum(t.user + t.system for t in (p.cpu_times() for p in processes))

    endpoint = diagram(lab.url, nodes=3000, check_gzip=True)
    rows = {}
    with requests.Session() as client:
        def fetch(encoding):
            with client.get(endpoint, headers={"Accept-Encoding": encoding}, stream=True, timeout=10) as r:
                r.raise_for_status()
                assert r.headers.get("Content-Encoding", "identity") == encoding
                assert "accept-encoding" in r.headers.get("Vary", "").lower()
                return r.raw.read(decode_content=False)

        expected = fetch("identity")
        for mode in ("identity", "gzip"):
            for _ in range(5):
                fetch(mode)
            total = 0
            start = cpu()
            for _ in range(requests_per_mode):
                payload = fetch(mode)
                total += len(payload)
                assert (gzip.decompress(payload) if mode == "gzip" else payload) == expected
            rows[mode] = dict(bytes_per_response=total / requests_per_mode,
                              nginx_cpu_ms=round((cpu() - start) * 1000, 2))
    lab.record("ADR-009", requests_per_mode=requests_per_mode, **rows)


def rolling(lab):
    from rolling_update import roll

    lab.add()
    original = list(lab.apps)
    lab.route(original)
    endpoint = diagram(lab.url)
    load(endpoint, seconds=2)
    result = load(endpoint, seconds=4, retry_disconnect=True,
                  change=lambda: roll(original, lab.add, lab.route, lab.stop))
    assert set(result["statuses"]) == {"200"}, result
    assert len(lab.apps) == 2 and set(original).isdisjoint(lab.apps)
    for port in original:
        log = (lab.dir / f"{port}.log").read_text(encoding="utf8", errors="replace")
        assert "Graceful shutdown complete" in log, port
    lab.record("ADR-002", replaced=len(original), **result)
