"""Báo cáo tiếng Việt, đọc từ trên xuống: KẾT LUẬN → bảng theo câu hỏi → việc cần sửa → so sánh phiên bản.

  import report
  report.build()                          # mọi nhãn đã đo; mốc so sánh = 'baseline'
  report.build(base='baseline', labels=['baseline', 'c_1a2b3c4'])
  report.build(base='c_1a2b3c4', labels=['c_1a2b3c4', 'c_9f8e7d6'])   # so sánh 2 commit bất kỳ

Mỗi dòng của bảng có MỤC TIÊU nên đánh giá được cả khi chỉ có một phiên bản. Ngưỡng nằm ở TARGETS (sửa tại đây).
Ký hiệu: ✅ đạt · ⚠️ cần chú ý · ❌ không đạt · ℹ️ thông tin (không có ngưỡng) · ⛔ không đo được (không qua cổng hợp lệ) · — chưa đo.
"""
import html
import json
import math
import pathlib

import pandas as pd

import aggregate as ag

nan = float("nan")
ICON = {"ok": "✅", "warn": "⚠️", "bad": "❌", "info": "ℹ️", "block": "⛔", "na": "—"}
LABEL_VI = {"ok": "Đạt", "warn": "Cần chú ý", "bad": "Không đạt", "info": "Thông tin", "block": "Không đo được", "na": "Chưa đo"}
SEVERITY = {"bad": 3, "block": 2, "warn": 1, "ok": 0, "info": 0, "na": 0}

# ---- ngưỡng đánh giá (đơn vị theo từng dòng). Sửa tại đây nếu đề bài yêu cầu khác.
TARGETS = {
    "p50_1": (50, 150),        # ms: ≤ ok → đạt; ≤ warn → chú ý
    "p95": (200, 500),         # ms (cùng ngưỡng cho @10/@50/@100)
    "p99_50": (500, 1000),     # ms
    "sql_per_req": (5, 10),    # câu SQL / request
    "rss_mb": (1500, 2048),    # MB (Xmx mặc định 2g)
    "s2_ratio": (3, 6),        # lần: large / tiny
    "s4": (0.7, 0.5),          # hiệu suất mở rộng dọc (≥ ok, ≥ warn)
    "b01_wrong": (20, 20),     # số lần sai tối đa trước khi bị chặn
    "sec3_pct": (99.9, 70),    # % đạt nhóm chống lạm dụng
}


# ================================================================== ô dữ liệu
class Cell:
    def __init__(self, v=None, why=None, text=None, fails=None, extra=None):
        self.v, self.why, self.text, self.fails, self.extra = v, why, text, fails or [], extra or {}

    @property
    def missing(self):
        return self.why is None and (self.v is None or (isinstance(self.v, float) and math.isnan(self.v)))


def fmt(x, d=1):
    """Số kiểu Việt Nam: dấu phẩy thập phân, dấu chấm phân cách nghìn."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    if isinstance(x, float) and math.isinf(x):
        return "∞"
    s = f"{x:,.{d}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def vi_reason(s):
    """Dịch lý do không đạt cổng sang tiếng Việt dễ hiểu."""
    if not s:
        return ""
    out = (s.replace("G2: ", "").replace("G3: ", "").replace("G3 sau tai: ", "")
            .replace("Locust bao hoa CPU", "máy đo Locust quá tải CPU")
            .replace("locust exit", "Locust thoát với mã lỗi").replace("0 request", "không có request")
            .replace("khong muc tai nao hop le", "không có mức tải nào hợp lệ"))
    out = out.replace("loi ", "có lỗi ")
    out = out.replace("CTRL ", "check đối chứng ").replace("ERROR ", "check gặp lỗi harness: ").replace("khong chay CTRL", "chưa chạy check đối chứng")
    return out


def from_v(v):
    return Cell(why=v.why) if v.why else Cell(v=v.v)


# ================================================================== fetchers (mỗi cái: (ctx, label) -> Cell)
def core(users, col):
    return lambda c, l: from_v(ag.pick(c.a, l, "core", users, col))


def f_p1(c, l):
    q = ag._rows(c.a, l, "core")
    if not len(q):
        return Cell()
    ok = q[q.g2_ok]
    if not len(ok):
        return Cell(why="G2: không có mức tải nào hợp lệ")
    r = ok.sort_values("rps").iloc[-1]
    return Cell(float(r.rps), extra={"users": int(r.users)})


def f_p5(c, l):
    q = ag._rows(c.a, l, "core")
    return Cell(float(q.fail_pct.max())) if len(q) else Cell()


def f_s1(c, l):
    q = ag._rows(c.a, l, "core")
    ok = q[q.g2_ok].sort_values("users")
    if not len(q):
        return Cell()
    if not len(ok):
        return Cell(why="G2: không có mức tải nào hợp lệ")
    peak = ok.rps.max()
    return Cell(float(ok[ok.rps >= 0.95 * peak].users.min()), extra={"peak": float(peak), "levels": [int(u) for u in ok.users]})


def f_s2(seed):
    return lambda c, l: from_v(ag.pick(c.a, l, "readheavy", 50, "p95", seed=seed))


def f_s2_ratio(c, l):
    a, b = f_s2("large")(c, l), f_s2("tiny")(c, l)
    if a.why or b.why:
        return Cell(why=a.why or b.why)
    return Cell(a.v / b.v if b.v else nan)


def f_s3(users):
    def f(c, l):
        q = ag._rows(c.a, l, "hot", users)
        if not len(q) or "lost_updates" not in q:
            return Cell()
        unc = float(q.uncounted_commits.iloc[0]) if "uncounted_commits" in q else 0.0
        return Cell(float(q.lost_updates.iloc[0]), extra={"uncounted": unc})
    return f


def f_s4(c, l):
    return from_v(ag.m_s4(2, 100)(c, l))


def f_checks(metric, gated=True):
    def f(c, l):
        rows, s = ag._checks_rows(c, l, metric)
        if rows is None:
            return Cell()
        if gated and not s["gate_G3"]["ok"]:
            return Cell(why="G3: " + "; ".join(s["gate_G3"]["reasons"]))
        pct, p, n, failed = ag.pass_rate(rows)
        return Cell(pct, fails=failed, extra={"p": p, "n": n})
    return f


def f_abuse(metric, extra_checks=None):
    def f(c, l):
        rows = []
        if len(c.abuse):
            rows += c.abuse[(c.abuse.label == l) & (c.abuse.metric == metric)].to_dict("records")
        if extra_checks:
            cr, _ = ag._checks_rows(c, l, extra_checks)
            rows += cr or []
        if not rows:
            return Cell()
        pct, p, n, failed = ag.pass_rate(rows)
        return Cell(pct, fails=failed, extra={"p": p, "n": n, "info": sum(r["status"] == "INFO" for r in rows)})
    return f


def f_sec6(c, l):
    return from_v(ag.m_sec6(c, l))


def f_abuse_metric(cid, key):
    return lambda c, l: Cell(ag.abuse_metric(c.abuse, l, cid, key))


def f_q1(c, l):
    t = ag.load_tests(l)
    if not t:
        return Cell()
    ok, why = ag.gate_g1(l)
    return Cell(1.0 if ok else 0.0, why=None, extra={"t": t, "why": why})


def f_q2(c, l):
    a = (ag.load_tests(l) or {}).get("archunit")
    return Cell(1.0 if a["ok"] else 0.0, extra=a) if a else Cell()


def f_build(c, l):
    b = ag.load_build(l)
    return Cell(b.get("build_s_warm"), extra=b) if b else Cell()


def f_startup(c, l):
    q = ag._rows(c.a, l, "core")
    return Cell(float(q.startup_s.median())) if len(q) else Cell()


# ================================================================== đánh giá
def lower(ok, warn):
    return lambda v: "ok" if v <= ok else ("warn" if v <= warn else "bad")


def higher(ok, warn):
    return lambda v: "ok" if v >= ok else ("warn" if v >= warn else "bad")


def zero(v):
    return "ok" if v == 0 else "bad"


def info(v):
    return "info"


def pct_rate(ok=100, warn=None):
    return lambda v: "ok" if v >= ok - 1e-9 else ("warn" if warn is not None and v >= warn else "bad")


def txt_pct(cell):
    e = cell.extra
    return f"{fmt(cell.v, 0)}% ({e.get('p', '?')}/{e.get('n', '?')})"


T = TARGETS
# (khu vực, mã, tên ngắn, câu hỏi, mục tiêu, fetch, rate, định dạng giá trị, giải thích)
ITEMS = [
    ("1. Build & kiểm thử", "Q1", "Test đơn vị", "Các test đơn vị / MockMvc có đạt không?", "0 test lỗi, ≥ 1 test", f_q1,
     lambda v: "ok" if v == 1 else "bad",
     lambda c: (f"{c.extra['t'].get('tests', 0)} test, {c.extra['t'].get('failures', 0)} lỗi, {c.extra['t'].get('skipped', 0)} bỏ qua"
                + (" — lỗi: " + vi_reason(c.extra['why']) if c.v != 1 else "")),
     "Cổng G1: nếu test đỏ thì chưa nên so sánh hiệu năng. Test Testcontainers bị bỏ qua khi máy không có Docker (bình thường trên Kaggle)."),
    ("1. Build & kiểm thử", "Q2", "Kiến trúc (ArchUnit)", "Code có tuân thủ các ràng buộc kiến trúc không?", "tất cả luật đạt", f_q2,
     lambda v: "ok" if v == 1 else "bad", lambda c: f"{c.extra.get('tests', 0)} luật ({', '.join(c.extra.get('classes', []))})",
     "Ví dụ: tầng domain không được phụ thuộc framework."),
    ("1. Build & kiểm thử", "Q3/R8", "Thời gian build", "Build lại mất bao lâu?", "—", f_build, info,
     lambda c: f"{fmt(c.v)} s · jar {fmt(c.extra.get('jar_mb'))} MB", "Chỉ mô tả; Q3 lấy lần build thứ hai (đã có thư viện) để so sánh công bằng."),

    ("2. Hiệu năng", "P3", "Thời gian xử lý 1 request", "Chỉ 1 người dùng: một request mất bao lâu (trung vị)?", f"≤ {T['p50_1'][0]} ms",
     core(1, "p50"), lower(*T["p50_1"]), lambda c: f"{fmt(c.v, 0)} ms", "Thời gian phục vụ thuần, chưa có hàng đợi — số ít nhiễu nhất."),
    ("2. Hiệu năng", "P2", "p95 @10 người dùng", "10 người dùng: 95% request xong trong bao lâu?", f"≤ {T['p95'][0]} ms",
     core(10, "p95"), lower(*T["p95"]), lambda c: f"{fmt(c.v, 0)} ms", ""),
    ("2. Hiệu năng", "P2", "p95 @50 người dùng", "50 người dùng cùng lúc: 95% request xong trong bao lâu? (SỐ CHÍNH)", f"≤ {T['p95'][0]} ms",
     core(50, "p95"), lower(*T["p95"]), lambda c: f"{fmt(c.v, 0)} ms", "Chất lượng dịch vụ khi tải vừa; đây là số dùng để so sánh các phiên bản."),
    ("2. Hiệu năng", "P2", "p95 @100 người dùng", "100 người dùng: 95% request xong trong bao lâu?", f"≤ {T['p95'][0]} ms",
     core(100, "p95"), lower(*T["p95"]), lambda c: f"{fmt(c.v, 0)} ms", ""),
    ("2. Hiệu năng", "P4", "p99 @50 người dùng", "50 người dùng: 1% request chậm nhất mất bao lâu?", f"≤ {T['p99_50'][0]} ms",
     core(50, "p99"), lower(*T["p99_50"]), lambda c: f"{fmt(c.v, 0)} ms", "Phát hiện đứng hình do GC hoặc khóa."),
    ("2. Hiệu năng", "P1", "Thông lượng tối đa", "Hệ thống phục vụ tối đa bao nhiêu request/giây?", "càng cao càng tốt", f_p1, info,
     lambda c: f"{fmt(c.v, 0)} req/s (tại {c.extra.get('users', '?')} người dùng)", "Chỉ tính các mức tải hợp lệ (qua cổng G2)."),
    ("2. Hiệu năng", "P5", "Tỉ lệ lỗi", "Có request nào trả sai kết quả không?", "0 %", f_p5, zero,
     lambda c: f"{fmt(c.v, 2)} %", "Cổng G2: nếu khác 0 thì các số hiệu năng khác mất ý nghĩa."),
    ("2. Hiệu năng", "R1", "CPU / request", "Mỗi request tốn bao nhiêu CPU (java + postgres)?", "càng thấp càng tốt", core(50, "cpu_ms_per_req"), info,
     lambda c: f"{fmt(c.v, 2)} ms CPU", "Hiệu quả của thiết kế, không phụ thuộc mức bão hòa."),
    ("2. Hiệu năng", "R2", "Số câu SQL / request", "Mỗi request chạy bao nhiêu câu SQL?", f"≤ {T['sql_per_req'][0]}",
     core(50, "sql_per_req"), lower(*T["sql_per_req"]), lambda c: f"{fmt(c.v, 2)} câu", "Số cao thường do N+1 truy vấn hoặc thiếu gộp truy vấn."),
    ("2. Hiệu năng", "R3", "Kích thước response", "Mỗi response nặng bao nhiêu?", "càng thấp càng tốt", core(50, "avg_bytes"), info,
     lambda c: f"{fmt(c.v, 0)} byte", ""),
    ("2. Hiệu năng", "R4", "RAM Java đỉnh", "Java dùng tối đa bao nhiêu RAM khi 100 người dùng?", f"≤ {T['rss_mb'][0]} MB",
     core(100, "app_rss_max"), lower(*T["rss_mb"]), lambda c: f"{fmt(c.v, 0)} MB", "Giới hạn heap cấu hình là 2 GB."),
    ("2. Hiệu năng", "R6", "Tổng GC pause", "Dọn rác bộ nhớ (GC) làm app đứng tổng cộng bao lâu?", "càng thấp càng tốt", core(100, "gc_pause_ms"), info,
     lambda c: f"{fmt(c.v, 0)} ms", "Giải thích phần đuôi độ trễ (p99)."),

    ("3. Khả năng mở rộng", "S1", "Điểm bão hòa", "Tăng người dùng: hệ thống chịu tốt tới khoảng bao nhiêu?", "càng cao càng tốt", f_s1, info,
     lambda c: f"~{fmt(c.v, 0)} người dùng (đỉnh {fmt(c.extra.get('peak'), 0)} req/s)", "Mức tải nhỏ nhất đạt ≥ 95% thông lượng đỉnh."),
    ("3. Khả năng mở rộng", "S2", "Dữ liệu tăng", "Dữ liệu lớn gấp 20 lần thì p95 chậm đi bao nhiêu lần?", f"≤ {T['s2_ratio'][0]} lần",
     f_s2_ratio, lower(*T["s2_ratio"]), lambda c: f"×{fmt(c.v, 1)}", "Phơi bày thiết kế truy vấn, chỉ mục, phân trang."),
    ("3. Khả năng mở rộng", "S3", "Mất cập nhật @10", "10 người cùng sửa 1 sơ đồ: có cập nhật nào bị ghi đè mất không?", "0",
     f_s3(10), zero, lambda c: f"{fmt(c.v, 0)} cập nhật mất", "BẤT BIẾN: khóa lạc quan (version) phải đảm bảo không bao giờ mất cập nhật."),
    ("3. Khả năng mở rộng", "S3", "Mất cập nhật @50", "50 người cùng sửa 1 sơ đồ: có cập nhật nào bị ghi đè mất không?", "0",
     f_s3(50), zero, lambda c: f"{fmt(c.v, 0)} cập nhật mất" + (f" (+{fmt(c.extra.get('uncounted'), 0)} commit client chưa kịp đếm)" if c.extra.get("uncounted") else ""), ""),
    ("3. Khả năng mở rộng", "S4", "Mở rộng theo số core", "Thêm 1 core cho app thì thông lượng tăng gần gấp đôi không?", f"≥ {fmt(T['s4'][0], 1)}",
     f_s4, higher(*T["s4"]), lambda c: f"{fmt(c.v, 2)}", "1,0 = tăng đúng tuyến tính."),

    ("4. Bảo mật", "SEC1", "Phân quyền", "Người không có quyền có xem/sửa/xóa được sơ đồ không?", "100 %", f_checks("SEC1"), pct_rate(),
     txt_pct, "Mỗi FAIL là một lỗ hổng thật (truy cập trái phép)."),
    ("4. Bảo mật", "SEC2", "Xác thực", "Token giả / sửa / hết hạn / dùng lại có bị từ chối không?", "100 %", f_checks("SEC2"), pct_rate(), txt_pct, ""),
    ("4. Bảo mật", "SEC3", "Chống lạm dụng", "Có chống được dò mật khẩu, spam đăng ký, quá tải request không?", "100 %", f_abuse("SEC3", "SEC3"),
     pct_rate(T["sec3_pct"][0], T["sec3_pct"][1]), txt_pct, "Gồm B01–B10 và AUTHN-10."),
    ("4. Bảo mật", "SEC3", "Số lần đoán sai tối đa", "Kẻ tấn công được thử sai bao nhiêu lần trước khi bị chặn?", f"≤ {T['b01_wrong'][0]} lần",
     f_abuse_metric("B01", "wrong_before_block"), lambda v: "bad" if math.isinf(v) else ("ok" if v <= T["b01_wrong"][0] else "bad"),
     lambda c: "không bao giờ bị chặn" if math.isinf(c.v) else f"{fmt(c.v, 0)} lần", "∞ nghĩa là có thể thử mật khẩu vô hạn."),
    ("4. Bảo mật", "SEC3", "Tốc độ đoán mật khẩu", "Kẻ tấn công đoán được tối đa bao nhiêu mật khẩu mỗi giây?", "càng thấp càng tốt",
     f_abuse_metric("B01", "attempts_per_s"), info, lambda c: f"{fmt(c.v, 1)} lần/giây", ""),
    ("4. Bảo mật", "SEC4", "Tấn công token", "Sửa payload JWT, nhầm loại token, dùng lại refresh token?", "100 %", f_abuse("SEC4"), pct_rate(), txt_pct, ""),
    ("4. Bảo mật", "SEC5", "Đầu vào bất thường", "Dữ liệu xấu / quá lớn có làm app lỗi 5xx hoặc treo không?", "100 %", f_abuse("SEC5", "SEC5"), pct_rate(), txt_pct, ""),
    ("4. Bảo mật", "SEC6", "Bảo mật sau khi chịu tải", "Chịu tải xong, các biện pháp bảo mật bắt buộc còn hiệu lực không?", "100 %", f_sec6, pct_rate(),
     lambda c: f"{fmt(c.v, 0)} %", "Phát hiện kiểm soát bị vô hiệu dưới tải cao."),
    ("4. Bảo mật", "SEC7", "Header bảo mật", "Có nosniff, CORS chặt, no-store, không lộ phiên bản?", "100 %", f_abuse("SEC7", "SEC7"), pct_rate(100, 60), txt_pct,
     "Mức nghiêm trọng thấp."),

    ("5. Toàn vẹn dữ liệu", "I1", "Bất biến dữ liệu", "Version cũ → 409, version +1, khôi phục đúng, 12 PUT đồng thời không mất cập nhật, xóa sơ đồ thì link chết?", "100 %",
     f_checks("I1"), pct_rate(), txt_pct, "Khẳng định không hồi quy nghiệp vụ cốt lõi."),
]


# ================================================================== lời khuyên cho từng lỗi
ADVICE = {
    "B01": ("Dò mật khẩu không bị chặn", "Kẻ tấn công thử vô hạn mật khẩu vào một tài khoản.",
            "Giới hạn số lần đăng nhập sai theo tài khoản + IP (ví dụ 5–10 lần/15 phút), trả 429 kèm Retry-After; hoặc dùng Bucket4j / Spring rate limiter."),
    "B02": ("Cơ chế khóa tài khoản", "Khóa vĩnh viễn gây từ chối dịch vụ; không khóa thì không chống được dò mật khẩu.", "Khóa tạm thời, tự mở sau vài phút."),
    "B03": ("Password spraying không bị chặn", "Thử 1 mật khẩu phổ biến trên nhiều tài khoản để né giới hạn theo tài khoản.", "Thêm giới hạn theo IP và giới hạn toàn cục cho /auth/login."),
    "B04": ("Giả X-Forwarded-For để né giới hạn", "Server tin header IP do client tự gửi.", "Chỉ tin X-Forwarded-For từ proxy đã biết; lấy IP từ kết nối."),
    "B05": ("Lộ tài khoản tồn tại qua thời gian phản hồi", "Email có thật chạy BCrypt (chậm), email giả trả về ngay → kẻ tấn công dò được ai có tài khoản.",
            "Luôn chạy một lần băm BCrypt giả khi không tìm thấy người dùng để thời gian bằng nhau."),
    "B06": ("Chính sách mật khẩu yếu", "Chấp nhận mật khẩu quá ngắn.", "Bắt buộc độ dài tối thiểu và chặn danh sách mật khẩu phổ biến."),
    "B07": ("Đăng ký hàng loạt không bị giới hạn", "Tạo vô hạn tài khoản rác từ một IP.", "Rate limit /auth/register theo IP; thêm CAPTCHA nếu mở công khai."),
    "B08": ("Không có rate limit toàn cục", "Một client có thể làm quá tải hệ thống bằng burst request.", "Thêm rate limit chung (filter hoặc ở reverse proxy như nginx)."),
    "B09": ("Dò token chia sẻ", "Token ngắn và không giới hạn thử → đoán được link chia sẻ.", "Token ≥ 22 ký tự ngẫu nhiên (SecureRandom) và rate limit /shares/{token}."),
    "B10": ("Dò refresh token", "Thử hàng loạt refresh token ngẫu nhiên không bị chặn.", "Rate limit /auth/refresh-token."),
    "T01": ("Sửa payload JWT", "Chữ ký không được kiểm tra đúng.", "Luôn xác thực chữ ký JWT trước khi đọc claim."),
    "T02": ("Dùng lại refresh token", "Refresh token cũ vẫn dùng được → đánh cắp token.", "Xoay vòng refresh token: dùng một lần rồi thu hồi."),
    "T03": ("Access token sau logout", "JWT stateless vẫn hợp lệ đến khi hết hạn.", "Chấp nhận được nếu access token ngắn hạn (≤ 15 phút), hoặc thêm danh sách thu hồi."),
    "T04": ("Nhầm loại token", "Refresh token dùng được như access token (hoặc ngược lại).", "Thêm claim loại token và kiểm tra ở filter."),
    "D01": ("JSON lồng quá sâu", "Có thể gây tràn stack / treo.", "Giới hạn độ sâu JSON (Jackson StreamReadConstraints)."),
    "D02": ("URL quá dài", "Có thể làm lỗi 5xx hoặc tốn tài nguyên.", "Giới hạn kích thước URL/header ở server hoặc proxy."),
    "D03": ("Header quá lớn", "Có thể làm lỗi 5xx hoặc tốn tài nguyên.", "Giới hạn kích thước header (server.max-http-request-header-size)."),
    "D04": ("Tìm kiếm nặng", "Chuỗi tìm kiếm dài hoặc ký tự đại diện LIKE làm chậm DB.", "Giới hạn độ dài từ khóa và escape ký tự % _."),
    "D05": ("Phương thức HTTP lạ", "TRACE hoặc method sai gây 5xx.", "Trả 405 cho method không hỗ trợ; tắt TRACE."),
    "D06": ("Body XML (XXE)", "Parser XML có thể đọc file trên server.", "Chỉ nhận application/json; tắt DTD nếu phải parse XML."),
    "H01": ("Phản hồi đăng nhập có thể bị cache", "Token có thể lưu trong cache trung gian.", "Thêm Cache-Control: no-store cho /auth/*."),
    "H02": ("CORS cho Origin lạ", "Website lạ gọi API thay mặt người dùng.", "Chỉ cho phép danh sách Origin cụ thể."),
    "H03": ("Lộ phiên bản qua header", "Giúp kẻ tấn công chọn lỗ hổng phù hợp.", "Ẩn header Server / X-Powered-By."),
    "AUTHN-10": ("Không chống dò mật khẩu", "Sau 20 lần sai vẫn không bị chặn.", "Xem B01."),
    "HTTP-01": ("Thiếu nosniff", "Trình duyệt có thể đoán sai kiểu nội dung.", "Thêm X-Content-Type-Options: nosniff."),
    "HTTP-02": ("CORS mở cho Origin lạ", "Xem H02.", "Giới hạn Origin."),
    "HTTP-03": ("Actuator mở cho khách", "Lộ cấu hình / heap dump.", "Yêu cầu xác thực cho /actuator/** hoặc tắt."),
    "INT-04": ("PUT đồng thời làm mất cập nhật", "Khóa lạc quan không hoạt động.", "Kiểm tra @Version và so version khi lưu."),
}


# ================================================================== xây mô hình
def _status(item, cell):
    if cell.why:
        return "block"
    if cell.missing:
        return "na"
    return item[6](cell.v)


def _text(item, cell, st):
    if st == "block":
        return "không đo được — " + vi_reason(cell.why)
    if st == "na":
        return "chưa đo"
    try:
        return item[7](cell)
    except Exception:
        return fmt(cell.v)


def label_meta(l):
    b = ag.load_build(l)
    return {"label": l, "commit": b.get("commit") or b.get("ref") or "?", "ref": b.get("ref", ""),
            "subject": b.get("subject", ""), "date": b.get("date", ""), "author": b.get("author", "")}


def worst(statuses):
    return max(statuses, key=lambda s: SEVERITY[s]) if statuses else "na"


def fail_list(ctx, l):
    """Các check / test bảo mật FAIL (kèm lời khuyên), nghiêm trọng trước."""
    out, seen = [], set()
    if len(ctx.checks):
        for src in ("standalone", "post-load"):
            r = ag._latest(ctx.checks, l, src)
            if r is not None:
                for x in r["results"]:
                    if x["status"] == "FAIL" and x["id"] not in seen:
                        seen.add(x["id"])
                        out.append({"id": x["id"], "nhom": x["metric"], "muc": 3 if x["crit"] else 2, "desc": x["desc"], "chi_tiet": x["detail"]})
    if len(ctx.abuse):
        for x in ctx.abuse[(ctx.abuse.label == l) & (ctx.abuse.status == "FAIL")].to_dict("records"):
            if x["id"] not in seen:
                seen.add(x["id"])
                out.append({"id": x["id"], "nhom": x["metric"], "muc": {"high": 3, "medium": 2, "low": 1}.get(x.get("severity"), 2),
                            "desc": x["title"], "chi_tiet": x["detail"]})
    for o in out:
        a = ADVICE.get(o["id"])
        o["tieu_de"], o["vi_sao"], o["cach_sua"] = a if a else (o["desc"], "", "")
    return sorted(out, key=lambda o: (-o["muc"], o["id"]))


def unusable(a, l):
    """Các cấu hình tải không đạt G2 → gộp theo nguyên nhân."""
    if not len(a):
        return []
    q = a[(a.label == l) & (~a.g2_ok) & (~a.scenario.str.startswith("case_"))]
    groups = {}
    for _, r in q.iterrows():
        cfg = f"{r['scenario']}{'/' + r['seed'] if r['seed'] != 'small' else ''}{'/' + r['tag'] if r['tag'] else ''} @{int(r['users'])}"
        groups.setdefault(vi_reason(r["g2_why"]), []).append(cfg)
    return [{"ly_do": k, "cau_hinh": v} for k, v in groups.items()]


COMPARE_METRICS = [("rps", "Thông lượng (req/s)", "cao"), ("p50", "p50 (ms)", "thap"), ("p95", "p95 (ms)", "thap"), ("p99", "p99 (ms)", "thap"),
                   ("cpu_ms_per_req", "CPU / request (ms)", "thap"), ("sql_per_req", "Số câu SQL / request", "thap"),
                   ("avg_bytes", "Byte / response", "thap"), ("fail_pct", "Tỉ lệ lỗi (%)", "thap")]
VERDICT_VI = {"tot hon": "✅ tốt hơn", "te hon": "❌ tệ hơn", "trong nhieu": "➖ không đổi đáng kể (trong khoảng nhiễu)"}


def vi_verdict(v):
    if v.startswith("khong so sanh"):
        return "⛔ không so sánh được — " + vi_reason(v[v.find("(") + 1:v.rfind(")")]).replace("G1 ", "build/test lỗi: ").replace("G2 ", "lần đo không hợp lệ: ")
    return VERDICT_VI.get(v, v)


def compare_tables(a, base, labels):
    out = []
    cmp_ = ag.compare(a, base=base) if len(a) else pd.DataFrame()
    names = {m: n for m, n, _ in COMPARE_METRICS}
    for l in labels:
        if l == base or not len(cmp_):
            continue
        q = cmp_[(cmp_.label == l) & (cmp_.scenario == "core") & (cmp_.tag == "") & (cmp_.metric.isin(names))]
        rows = []
        for u in sorted(q.users.unique()):
            for m, n, _ in COMPARE_METRICS:
                r = q[(q.users == u) & (q.metric == m)]
                if len(r):
                    r = r.iloc[0]
                    rows.append({"muc_tai": int(u), "thuoc_do": n, "mốc": r["baseline"], "moi": r["value"], "delta": r["delta_%"],
                                 "ket_luan": vi_verdict(r["verdict"])})
        out.append({"label": l, "base": base, "rows": rows})
    return out


def build_model(base="baseline", labels=None):
    runs = ag.load_runs()
    a = ag.aggregate(runs) if len(runs) else runs
    ctx = ag.Ctx(a if len(a) else pd.DataFrame(columns=ag.KEYS + ["g2_ok"]))
    all_labels = sorted(set(a.label) if len(a) else set()) or ["baseline"]
    if len(ctx.checks):
        all_labels = sorted(set(all_labels) | set(ctx.checks.label))
    labels = labels or sorted(all_labels, key=lambda x: (x != base, x))
    labels = [base] + [l for l in labels if l != base]      # mốc luôn là cột đầu tiên
    areas = {}
    for it in ITEMS:
        row = {"ma": it[1], "ngan": it[2], "cau_hoi": it[3], "muc_tieu": it[4], "y_nghia": it[8], "cells": {}}
        for l in labels:
            try:
                cell = it[5](ctx, l)
            except Exception as e:
                cell = Cell(why=f"lỗi tổng hợp {type(e).__name__}")
            st = _status(it, cell)
            row["cells"][l] = {"status": st, "text": _text(it, cell, st), "fails": cell.fails}
        areas.setdefault(it[0], []).append(row)
    verdict = {}
    for area, rows in areas.items():
        for l in labels:
            sts = [r["cells"][l]["status"] for r in rows]
            bad = [r["ngan"] for r in rows if r["cells"][l]["status"] == "bad"]
            warn = [r["ngan"] for r in rows if r["cells"][l]["status"] == "warn"]
            blk = [r["ngan"] for r in rows if r["cells"][l]["status"] == "block"]
            main = worst([s for s in sts if s != "na"] or ["na"])
            if main == "bad":
                sent = "Không đạt: " + "; ".join(bad[:4]) + ("…" if len(bad) > 4 else "")
            elif main == "block":
                sent = "Chưa kết luận được vì không đo được: " + "; ".join(blk[:3]) + ("…" if len(blk) > 3 else "")
            elif main == "warn":
                sent = "Cần chú ý: " + "; ".join(warn[:4])
            elif main == "na":
                sent = "Chưa đo."
            else:
                sent = "Các mục có ngưỡng đều đạt."
            if main in ("bad", "warn") and blk:
                sent += f" (và {len(blk)} mục không đo được)"
            verdict[(area, l)] = {"status": main, "text": sent}
    series = {}
    if len(a):
        c = a[(a.scenario == "core") & (a.tag == "") & (a.seed == "small") & (a.instances == 1) & (a.cpus_key == "free")]
        for l in labels:
            g = c[c.label == l].sort_values("users")
            series[l] = [{"users": int(r.users), "rps": float(r.rps), "p95": float(r.p95), "ok": bool(r.g2_ok)} for _, r in g.iterrows()]
    return {"labels": labels, "base": base, "meta": {l: label_meta(l) for l in labels}, "areas": areas, "verdict": verdict,
            "fails": {l: fail_list(ctx, l) for l in labels}, "unusable": {l: unusable(a, l) for l in labels},
            "compare": compare_tables(a, base, labels), "series": series, "targets": TARGETS}


def new_regressions(model):
    """Lỗi bảo mật FAIL ở phiên bản mới mà mốc không có."""
    out = {}
    b = {f["id"] for f in model["fails"].get(model["base"], [])}
    for l in model["labels"]:
        if l != model["base"]:
            out[l] = [f for f in model["fails"][l] if f["id"] not in b]
    return out


# ================================================================== HTML
CSS = """
.br{--bg:#fff;--fg:#1d2330;--mut:#667085;--line:#e4e7ec;--card:#f8f9fb;--ok:#067647;--okb:#e7f6ec;--warn:#b54708;--warnb:#fff4e0;--bad:#b42318;--badb:#fdecea;--blk:#475467;--blkb:#eef0f4;--inf:#175cd3;--infb:#eaf1fe;
font:15px/1.55 -apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg);max-width:1100px;margin:0 auto;padding:20px 16px}
@media(prefers-color-scheme:dark){.br{--bg:#14171f;--fg:#e6e9f0;--mut:#98a2b3;--line:#2a3040;--card:#1b1f2a;--ok:#6ce9a6;--okb:#12301f;--warn:#fdb022;--warnb:#33240a;--bad:#fda29b;--badb:#3a1512;--blk:#b0b8c9;--blkb:#242a38;--inf:#84adff;--infb:#16233f}}
.br h1{font-size:24px;margin:0 0 4px}.br h2{font-size:19px;margin:30px 0 10px;border-bottom:2px solid var(--line);padding-bottom:6px}.br h3{font-size:16px;margin:20px 0 8px}
.br .sub{color:var(--mut);margin:0 0 12px}.br table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:14px}
.br th,.br td{border:1px solid var(--line);padding:7px 9px;vertical-align:top;text-align:left}.br th{background:var(--card);font-weight:600}
.br .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px}.br .card{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:var(--card)}
.br .card b{display:block;margin-bottom:2px}.br .card small{color:var(--mut)}
.br .s-ok{background:var(--okb);color:var(--ok)}.br .s-warn{background:var(--warnb);color:var(--warn)}.br .s-bad{background:var(--badb);color:var(--bad)}
.br .s-block{background:var(--blkb);color:var(--blk)}.br .s-info{background:var(--infb);color:var(--inf)}.br .s-na{color:var(--mut)}
.br .box{border:1px solid var(--line);border-left:4px solid var(--warn);background:var(--warnb);border-radius:6px;padding:10px 14px;margin:12px 0}
.br .note{color:var(--mut);font-size:13px}.br code{background:var(--card);padding:1px 5px;border-radius:4px;font-size:13px}
.br .code{white-space:nowrap;color:var(--mut);font-size:12px}.br svg{max-width:100%;height:auto}.br .legend span{margin-right:14px;font-size:13px}
"""


def e(x):
    return html.escape(str(x))


def svg_chart(series, key, title, unit, colors):
    W, H, L, B, T_, R = 440, 250, 54, 36, 28, 12
    pts = [p[key] for s in series.values() for p in s if p[key] == p[key]]
    xs = [p["users"] for s in series.values() for p in s]
    if not pts or not xs:
        return ""
    xmax, ymax = max(xs), max(pts) * 1.1 or 1
    sx = lambda x: L + (W - L - R) * x / xmax
    sy = lambda y: H - B - (H - B - T_) * y / ymax
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{e(title)}"><text x="{L}" y="16" font-size="13" font-weight="600" fill="currentColor">{e(title)} ({e(unit)})</text>']
    for i in range(5):
        y = ymax * i / 4
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{sy(y):.1f}" y2="{sy(y):.1f}" stroke="currentColor" opacity=".15"/>'
                 f'<text x="{L - 6}" y="{sy(y) + 4:.1f}" font-size="10" text-anchor="end" fill="currentColor" opacity=".7">{fmt(y, 0)}</text>')
    for x in sorted(set(xs)):
        g.append(f'<text x="{sx(x):.1f}" y="{H - 18}" font-size="10" text-anchor="middle" fill="currentColor" opacity=".7">{x}</text>')
    g.append(f'<text x="{(L + W - R) / 2:.0f}" y="{H - 4}" font-size="10" text-anchor="middle" fill="currentColor" opacity=".7">số người dùng đồng thời</text>')
    for i, (l, s) in enumerate(series.items()):
        col = colors[i % len(colors)]
        s = [p for p in s if p[key] == p[key]]
        if len(s) > 1:
            g.append(f'<polyline fill="none" stroke="{col}" stroke-width="2" points="{" ".join(f"{sx(p['users']):.1f},{sy(p[key]):.1f}" for p in s)}"/>')
        for p in s:
            fill = col if p["ok"] else "none"
            g.append(f'<circle cx="{sx(p["users"]):.1f}" cy="{sy(p[key]):.1f}" r="4" fill="{fill}" stroke="{col}" stroke-width="2"><title>{e(l)} · {p["users"]} người dùng: {fmt(p[key], 0)} {e(unit)}{"" if p["ok"] else " (không hợp lệ — máy đo quá tải hoặc có lỗi)"}</title></circle>')
    g.append("</svg>")
    return "".join(g)


def cell_html(c):
    return f'<td class="s-{c["status"]}">{ICON[c["status"]]} {e(c["text"])}</td>'


def render_fragment(m):
    labels, base = m["labels"], m["base"]
    colors = ["#2563eb", "#dc6803", "#079455", "#9e3ddd", "#d92d20"]
    h = ['<div class="br">', f"<style>{CSS}</style>", "<h1>Báo cáo kiểm thử &amp; benchmark DiagramIO</h1>"]
    h.append('<p class="sub">Đọc từ trên xuống: <b>kết luận</b> → <b>bảng theo câu hỏi</b> → <b>việc cần sửa</b> → <b>so sánh phiên bản</b>.</p>')
    # --- phiên bản
    h.append("<h2>Phiên bản đã đo</h2><table><tr><th>Nhãn</th><th>Commit</th><th>Mô tả commit</th><th>Vai trò</th></tr>")
    for l in labels:
        mt = m["meta"][l]
        role = "<b>Mốc so sánh (baseline)</b>" if l == base else ("Phiên bản mới" if len(labels) > 1 else "")
        h.append(f"<tr><td><b>{e(l)}</b></td><td><code>{e(mt['commit'])}</code></td><td>{e(mt['subject'] or '—')}</td><td>{role}</td></tr>")
    h.append("</table>")
    h.append(f'<p class="note"><b>Baseline</b> là phiên bản gốc (commit <code>{e(m["meta"][base]["commit"])}</code>) dùng làm <b>mốc</b>: '
             "mọi phiên bản mới được so với nó để biết nhanh hơn hay chậm hơn, an toàn hơn hay kém hơn. "
             + ("Hiện mới đo một phiên bản nên chưa có phần so sánh; mỗi dòng được chấm theo <b>mục tiêu</b> ghi sẵn." if len(labels) == 1 else "") + "</p>")
    # --- kết luận
    h.append("<h2>Kết luận nhanh</h2>")
    for l in labels:
        if len(labels) > 1:
            h.append(f"<h3>{e(l)}</h3>")
        h.append('<div class="cards">')
        for area in m["areas"]:
            v = m["verdict"][(area, l)]
            h.append(f'<div class="card s-{v["status"]}"><b>{ICON[v["status"]]} {e(area)} — {LABEL_VI[v["status"]]}</b><small>{e(v["text"])}</small></div>')
        h.append("</div>")
    # --- không dùng được
    for l in labels:
        u = m["unusable"][l]
        if u:
            h.append(f'<div class="box"><b>⛔ Một số số liệu của "{e(l)}" không dùng được</b><ul>')
            for g in u:
                h.append(f"<li><b>Lý do:</b> {e(g['ly_do'])}.<br><span class=\"note\">Các cấu hình: {e(', '.join(g['cau_hinh']))}</span></li>")
            if any("Locust" in g["ly_do"] for g in u):
                h.append("<li><b>Cách xử lý:</b> máy đo (Locust) hết CPU nên con số không phản ánh server. Chạy lại <b>Bước 7</b> để tự chọn số process Locust, "
                         "đo lại các mức tải bị ⛔, hoặc giảm mức tải xuống (máy 4 vCPU nên dừng ở ≈ 30 người dùng).</li>")
            h.append("</ul>Chúng bị ẩn khỏi bảng để không ai đọc nhầm.</div>")
    # --- bảng theo câu hỏi
    h.append("<h2>Chi tiết theo câu hỏi</h2>")
    h.append('<p class="note">✅ đạt · ⚠️ cần chú ý · ❌ không đạt · ℹ️ thông tin (không có ngưỡng) · ⛔ không đo được · — chưa đo.</p>')
    for area, rows in m["areas"].items():
        h.append(f"<h3>{e(area)}</h3><table><tr><th>Câu hỏi</th><th>Mục tiêu</th>" + "".join(f"<th>{e(l)}</th>" for l in labels) + "<th>Ý nghĩa</th></tr>")
        for r in rows:
            h.append(f'<tr><td>{e(r["cau_hoi"])}<br><span class="code">{e(r["ma"])}</span></td><td>{e(r["muc_tieu"])}</td>'
                     + "".join(cell_html(r["cells"][l]) for l in labels) + f'<td class="note">{e(r["y_nghia"])}</td></tr>')
        h.append("</table>")
    # --- biểu đồ
    if any(m["series"].values()):
        h.append("<h2>Đường cong tải (S1)</h2><p class=\"note\">Chấm đặc = lần đo hợp lệ; chấm rỗng = không hợp lệ (máy đo quá tải hoặc có lỗi) — đừng đọc số ở chấm rỗng.</p>")
        h.append('<div class="legend">' + "".join(f'<span><b style="color:{colors[i % 5]}">●</b> {e(l)}</span>' for i, l in enumerate(m["series"])) + "</div>")
        h.append('<div style="display:flex;flex-wrap:wrap;gap:12px">' + svg_chart(m["series"], "rps", "Thông lượng", "req/s", colors)
                 + svg_chart(m["series"], "p95", "Độ trễ p95", "ms", colors) + "</div>")
    # --- việc cần sửa
    h.append("<h2>Việc cần sửa (theo thứ tự ưu tiên)</h2>")
    reg = new_regressions(m)
    for l in labels:
        fl = m["fails"][l]
        if not fl:
            h.append(f"<p>✅ <b>{e(l)}</b>: không có kiểm tra bảo mật nào FAIL.</p>")
            continue
        if len(labels) > 1:
            h.append(f"<h3>{e(l)}</h3>")
        if l in reg and reg[l]:
            h.append(f'<div class="box"><b>❌ Lỗi MỚI so với {e(base)}:</b> {e(", ".join(f["id"] for f in reg[l]))}</div>')
        h.append("<table><tr><th>Mức</th><th>Mã</th><th>Vấn đề</th><th>Vì sao nguy hiểm</th><th>Gợi ý sửa</th></tr>")
        for f in fl:
            lv = {3: "Cao", 2: "Trung bình", 1: "Thấp"}[f["muc"]]
            h.append(f'<tr><td class="s-{"bad" if f["muc"] == 3 else "warn"}">{lv}</td><td><code>{e(f["id"])}</code></td><td>{e(f["tieu_de"])}'
                     f'<br><span class="note">{e(f["chi_tiet"])}</span></td><td>{e(f["vi_sao"])}</td><td>{e(f["cach_sua"])}</td></tr>')
        h.append("</table>")
    # --- so sánh
    h.append("<h2>So sánh phiên bản</h2>")
    if not m["compare"]:
        h.append('<p class="note">Chưa có phiên bản thứ hai để so sánh. Dùng <b>Bước 13</b> để đo một commit khác trên nhánh <code>main</code>, rồi chạy lại báo cáo.</p>')
    for ct in m["compare"]:
        h.append(f'<h3><code>{e(ct["label"])}</code> so với mốc <code>{e(ct["base"])}</code></h3>')
        h.append('<p class="note">Chỉ so sánh khi cả hai phiên bản qua cổng G1 (test) và G2 (lần đo hợp lệ). '
                 '"Không đổi đáng kể" nghĩa là chênh lệch nhỏ hơn mức nhiễu giữa các lần đo lặp (hoặc 3 %) nên <b>không được kết luận</b> tốt hơn hay tệ hơn.</p>')
        if reg.get(ct["label"]):
            h.append(f'<div class="box"><b>❌ Lỗi bảo mật mới:</b> {e(", ".join(f["id"] for f in reg[ct["label"]]))}</div>')
        h.append(f"<table><tr><th>Số người dùng</th><th>Thước đo</th><th>{e(ct['base'])}</th><th>{e(ct['label'])}</th><th>Thay đổi</th><th>Kết luận</th></tr>")
        for r in ct["rows"]:
            d = "—" if r["delta"] != r["delta"] else f"{'+' if r['delta'] > 0 else ''}{fmt(r['delta'], 1)} %"
            h.append(f"<tr><td>{r['muc_tai']}</td><td>{e(r['thuoc_do'])}</td><td>{fmt(r['mốc'], 2)}</td><td>{fmt(r['moi'], 2)}</td><td>{d}</td><td>{e(r['ket_luan'])}</td></tr>")
        h.append("</table>")
        # bảng điểm chênh lệch theo khu vực
        h.append("<p><b>Tóm tắt các dòng có mục tiêu:</b></p><table><tr><th>Câu hỏi</th><th>Mốc</th><th>Mới</th></tr>")
        for area, rows in m["areas"].items():
            for r in rows:
                b, n = r["cells"][ct["base"]], r["cells"][ct["label"]]
                if b["status"] != n["status"] and "na" not in (b["status"], n["status"]):
                    h.append(f'<tr><td>{e(r["cau_hoi"])}</td>{cell_html(b)}{cell_html(n)}</tr>')
        h.append("</table>")
    h.append('<p class="note">Mã trong ngoặc (P1, R2, SEC3…) tra cứu trong bảng thang đo ở đầu notebook. Ngưỡng đánh giá chỉnh trong <code>report.TARGETS</code>.</p></div>')
    return "".join(h)


def render_html(m):
    return ('<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>Báo cáo DiagramIO</title></head><body style=\"margin:0\">" + render_fragment(m) + "</body></html>")


# ================================================================== Markdown
def render_md(m):
    labels, base = m["labels"], m["base"]
    o = ["# Báo cáo kiểm thử & benchmark DiagramIO", ""]
    o += ["## Phiên bản đã đo", "", "| Nhãn | Commit | Mô tả | Vai trò |", "|---|---|---|---|"]
    for l in labels:
        mt = m["meta"][l]
        o.append(f"| {l} | `{mt['commit']}` | {mt['subject'] or '—'} | {'mốc (baseline)' if l == base else 'phiên bản mới'} |")
    o += ["", "## Kết luận nhanh", ""]
    for l in labels:
        o.append(f"**{l}**" if len(labels) > 1 else "")
        for area in m["areas"]:
            v = m["verdict"][(area, l)]
            o.append(f"- {ICON[v['status']]} **{area}** — {LABEL_VI[v['status']]}. {v['text']}")
        o.append("")
    for area, rows in m["areas"].items():
        o += [f"## {area}", "", "| Câu hỏi | Mục tiêu | " + " | ".join(labels) + " |", "|---|---|" + "---|" * len(labels)]
        for r in rows:
            o.append(f"| {r['cau_hoi']} (`{r['ma']}`) | {r['muc_tieu']} | " + " | ".join(
                f"{ICON[r['cells'][l]['status']]} {r['cells'][l]['text']}".replace("|", "/") for l in labels) + " |")
        o.append("")
    o += ["## Việc cần sửa", ""]
    for l in labels:
        o.append(f"**{l}**" if len(labels) > 1 else "")
        if not m["fails"][l]:
            o.append("- ✅ Không có kiểm tra bảo mật nào FAIL.")
        for f in m["fails"][l]:
            o.append(f"- `{f['id']}` **{f['tieu_de']}** — {f['vi_sao']} *Sửa:* {f['cach_sua']}")
    o += ["", "## So sánh phiên bản", ""]
    if not m["compare"]:
        o.append("Chưa có phiên bản thứ hai để so sánh.")
    for ct in m["compare"]:
        o += [f"### {ct['label']} so với {ct['base']}", "", f"| Người dùng | Thước đo | {ct['base']} | {ct['label']} | Thay đổi | Kết luận |", "|---|---|---|---|---|---|"]
        for r in ct["rows"]:
            d = "—" if r["delta"] != r["delta"] else f"{'+' if r['delta'] > 0 else ''}{fmt(r['delta'], 1)} %"
            o.append(f"| {r['muc_tai']} | {r['thuoc_do']} | {fmt(r['mốc'], 2)} | {fmt(r['moi'], 2)} | {d} | {r['ket_luan']} |")
        o.append("")
    return "\n".join(o)


def build(base="baseline", labels=None, out_dir=None):
    """Ghi report.html + report.md (+ report.json) và trả về (đường dẫn html, mô hình)."""
    m = build_model(base, labels)
    out = pathlib.Path(out_dir) if out_dir else ag.REPORT
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.html").write_text(render_html(m), encoding="utf-8")
    (out / "report.md").write_text(render_md(m), encoding="utf-8")
    slim = {k: v for k, v in m.items() if k != "verdict"}
    slim["verdict"] = {f"{a}|{l}": v for (a, l), v in m["verdict"].items()}
    (out / "report.json").write_text(json.dumps(slim, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return out / "report.html", m


def show(base="baseline", labels=None):
    """Dùng trong notebook: build rồi hiển thị ngay."""
    from IPython.display import HTML, display
    path, m = build(base, labels)
    display(HTML(render_fragment(m)))
    print("Đã ghi:", path, "(+ report.md, report.json)")
    return m
