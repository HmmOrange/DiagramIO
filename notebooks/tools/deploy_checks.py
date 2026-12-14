"""Phép đo phía client cho notebook triển khai."""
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
