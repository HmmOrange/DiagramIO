#!/usr/bin/env python3
"""Kiểm cấu trúc ADR trong docs/adr theo quy ước ở ADR-017.

    python scripts/check_adr.py            # kiểm docs/adr
    python scripts/check_adr.py <thư mục>  # kiểm thư mục khác (dùng khi thử script)

Thoát mã 0 nếu không có lỗi, 1 nếu có. Chỉ dùng thư viện chuẩn.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "docs" / "adr"

STATUSES = {"Proposed", "Accepted", "Rejected", "Deprecated"}
SUPERSEDED_RE = re.compile(r"^Superseded by ADR-(\d{3})$")
SECTIONS = ["Bối cảnh", "Quyết định", "Phương án đã cân nhắc", "Hệ quả", "Kiểm chứng"]
REQUIRED_FIELDS = ["Trạng thái", "Người phụ trách"]
# Mục phải có nội dung thật (không TODO) khi ADR đã Accepted
FILLED_WHEN_ACCEPTED = ["Quyết định", "Kiểm chứng"]

FILE_RE = re.compile(r"^(\d{3})-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
TITLE_RE = re.compile(r"^# ADR-(\d{3}): (\S.*)$")
FIELD_RE = re.compile(r"^- \*\*(.+?):\*\*\s*(.*)$")
REF_RE = re.compile(r"(?<![\w-])ADR-(\d{3})(?!\d)")
ROW_RE = re.compile(r"^\|\s*\[(\d{3})\]\(([^)\s]+)\)\s*\|(.*)\|\s*$")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def parse_adr(path):
    """Trả về (số, tiêu đề, trường, {mục: nội dung}, danh sách mục theo thứ tự, lỗi)."""
    errors = []
    text = COMMENT_RE.sub("", path.read_text(encoding="utf-8"))
    lines = text.splitlines()
    non_empty = [line for line in lines if line.strip()]

    number, title = None, None
    title_match = TITLE_RE.match(non_empty[0]) if non_empty else None
    if title_match:
        number, title = title_match.group(1), title_match.group(2).strip()
    else:
        errors.append("dòng đầu phải có dạng '# ADR-NNN: Tiêu đề'")

    fields, sections, order, current = {}, {}, [], None
    for line in lines:
        if line.startswith("## "):
            current = line[3:].strip()
            order.append(current)
            sections[current] = []
        elif current is None:
            field = FIELD_RE.match(line)
            if field:
                fields[field.group(1).strip()] = field.group(2).strip()
        else:
            sections[current].append(line)
    bodies = {name: "\n".join(body).strip() for name, body in sections.items()}
    return number, title, fields, bodies, order, errors


def check_adr(path, number_in_name, existing_numbers):
    number, title, fields, bodies, order, errors = parse_adr(path)
    if number is not None and number != number_in_name:
        errors.append(f"tiêu đề ghi ADR-{number} nhưng tên file là {number_in_name}")

    for name in REQUIRED_FIELDS:
        if not fields.get(name):
            errors.append(f"thiếu trường '- **{name}:** ...' trước mục đầu tiên")

    status = fields.get("Trạng thái", "")
    superseded = SUPERSEDED_RE.match(status)
    if status and status not in STATUSES and not superseded:
        errors.append(f"trạng thái '{status}' không hợp lệ; dùng {sorted(STATUSES)} "
                      "hoặc 'Superseded by ADR-NNN'")
    if superseded and superseded.group(1) not in existing_numbers:
        errors.append(f"bị thay bởi ADR-{superseded.group(1)} nhưng ADR đó không tồn tại")

    present = [name for name in order if name in SECTIONS]
    missing = [name for name in SECTIONS if name not in present]
    if missing:
        errors.append("thiếu mục: " + ", ".join(f"'## {name}'" for name in missing))
    elif present != SECTIONS:
        errors.append("năm mục bắt buộc phải theo thứ tự: " + " → ".join(SECTIONS))
    duplicated = {name for name in order if order.count(name) > 1}
    if duplicated:
        errors.append("mục bị lặp: " + ", ".join(sorted(duplicated)))

    if status == "Accepted":
        for name in FILLED_WHEN_ACCEPTED:
            body = bodies.get(name, "")
            if not body:
                errors.append(f"ADR Accepted nhưng mục '{name}' trống")
            elif "TODO" in body:
                errors.append(f"ADR Accepted nhưng mục '{name}' còn TODO")

    full_text = COMMENT_RE.sub("", path.read_text(encoding="utf-8"))
    for ref in sorted(set(REF_RE.findall(full_text)) - existing_numbers):
        errors.append(f"nhắc tới ADR-{ref} nhưng không có file ADR-{ref}")

    owner = fields.get("Người phụ trách", "")
    return errors, (title, status, owner)


def check_readme(readme, summaries):
    errors = []
    if not readme.exists():
        return ["thiếu README.md (bảng tóm tắt)"]
    rows = {}
    for line_no, line in enumerate(readme.read_text(encoding="utf-8").splitlines(), 1):
        row = ROW_RE.match(line)
        if not row:
            continue
        number, link, rest = row.group(1), row.group(2), row.group(3)
        cells = [cell.strip() for cell in rest.split("|")]
        if number in rows:
            errors.append(f"dòng {line_no}: ADR-{number} xuất hiện hai lần trong bảng")
            continue
        rows[number] = (link, cells, line_no)

    for number, (file_name, (title, status, owner)) in sorted(summaries.items()):
        if number not in rows:
            errors.append(f"bảng thiếu dòng cho ADR-{number} ({file_name})")
            continue
        link, cells, line_no = rows.pop(number)
        if link != file_name:
            errors.append(f"dòng {line_no}: ADR-{number} trỏ tới '{link}', file thật là '{file_name}'")
        if len(cells) < 3:
            errors.append(f"dòng {line_no}: cần cột Tiêu đề | Trạng thái | Người phụ trách")
            continue
        for label, expected, actual in (("tiêu đề", title, cells[0]),
                                        ("trạng thái", status, cells[1]),
                                        ("người phụ trách", owner, cells[2])):
            if expected != actual:
                errors.append(f"dòng {line_no}: {label} ADR-{number} là '{actual}' "
                              f"nhưng file chi tiết ghi '{expected}'")
    for number, (link, _, line_no) in sorted(rows.items()):
        errors.append(f"dòng {line_no}: bảng có ADR-{number} ({link}) nhưng không có file")
    return errors


def main(argv):
    adr_dir = pathlib.Path(argv[1]) if len(argv) > 1 else DEFAULT_DIR
    if not adr_dir.is_dir():
        print(f"Không thấy thư mục {adr_dir}")
        return 1

    problems = []
    files, numbers = {}, {}
    for path in sorted(adr_dir.glob("*.md")):
        if path.name == "README.md":
            continue
        match = FILE_RE.match(path.name)
        if not match:
            problems.append((path.name, ["tên file phải có dạng NNN-ten-ngan.md (chữ thường, không dấu)"]))
            continue
        number = match.group(1)
        if number in numbers:
            problems.append((path.name, [f"trùng số với {numbers[number]}"]))
            continue
        numbers[number] = path.name
        files[number] = path

    existing = set(files) - {"000"}
    summaries = {}
    for number, path in sorted(files.items()):
        if number == "000":  # mẫu, không phải ADR thật
            continue
        errors, summary = check_adr(path, number, existing)
        summaries[number] = (path.name, summary)
        if errors:
            problems.append((path.name, errors))
    if "000" not in files:
        problems.append(("000-template.md", ["thiếu file mẫu"]))

    readme_errors = check_readme(adr_dir / "README.md", summaries)
    if readme_errors:
        problems.append(("README.md", readme_errors))

    if problems:
        total = sum(len(errors) for _, errors in problems)
        print(f"ADR: {total} lỗi")
        for name, errors in problems:
            for error in errors:
                print(f"  {name}: {error}")
        return 1
    print(f"ADR: {len(summaries)} ADR hợp lệ, bảng tóm tắt khớp.")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv))
