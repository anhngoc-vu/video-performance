"""Đọc danh sách link, lấy số liệu, tổng hợp và xuất Excel.

Dùng dòng lệnh:  .venv/bin/python report.py danh-sach.xlsx
"""
import csv
import io
import re
import sys
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import stats

OUT_DIR = Path(__file__).parent / "reports"
URL_RE = re.compile(r"https?://[^\s,;\"'<>]+")

# Tên cột được nhận diện trong file/dữ liệu dán vào (không phân biệt dấu, hoa thường).
HEADERS = {
    "name": ("kol", "koc", "ten", "name", "creator", "kenh", "channel"),
    "cost": ("chi phi", "cost", "gia", "booking", "budget", "phi"),
    "views": ("view", "views", "luot xem"),
    "likes": ("like", "likes", "reaction", "tim"),
    "comments": ("comment", "comments", "binh luan", "cmt"),
    "shares": ("share", "shares", "chia se"),
}


def _plain(text):
    text = unicodedata.normalize("NFD", str(text or "").lower().replace("đ", "d"))
    return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip()


def _number(value):
    """Đọc '15.000.000', '15,000,000đ', '15tr', '1.5tr', '500k', '9,9K'."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    s = _plain(value).replace("vnd", "").replace("d", "").replace(" ", "")
    m = re.fullmatch(r"([\d.,]+)(k|m|b|tr|trieu)?", s.replace("trieu", "tr"))
    if not m:
        return None
    num, unit = m.group(1), m.group(2)
    try:
        if unit:
            return float(num.replace(",", ".")) * {"k": 1e3, "m": 1e6, "b": 1e9, "tr": 1e6}[unit]
        return int(re.sub(r"[.,]", "", num))
    except ValueError:
        return None


def _column(header):
    words = _plain(header)
    for key, names in HEADERS.items():
        if any(re.search(r"\b%s\b" % n, words) for n in names):
            return key
    return None


def parse_rows(table):
    """table: list các dòng, mỗi dòng là list ô. Trả về list {url, name, cost, ...}."""
    columns, items, seen = {}, [], set()
    for cells in table:
        cells = ["" if c is None else c for c in cells]
        urls = [u.rstrip(").]") for c in cells for u in URL_RE.findall(str(c))]
        if not urls:
            found = {i: _column(c) for i, c in enumerate(cells)}
            found = {i: k for i, k in found.items() if k}
            if found:
                columns = found
            continue
        extra = {}
        for i, key in columns.items():
            if i < len(cells) and str(cells[i]).strip() and not URL_RE.search(str(cells[i])):
                value = str(cells[i]).strip() if key == "name" else _number(cells[i])
                if value is not None:
                    extra[key] = value
        for url in urls:
            if url not in seen:
                seen.add(url)
                # Một dòng nhiều link: chi phí/số nhập tay chỉ tính cho link đầu.
                items.append({"url": url, **(extra if url == urls[0] else
                              {k: v for k, v in extra.items() if k == "name"})})
    return items


def parse_text(text):
    """Nội dung dán vào: mỗi dòng một link, hoặc dán nguyên bảng từ Excel/Sheets."""
    lines = [l for l in text.splitlines() if l.strip()]
    if any("\t" in l for l in lines):
        return parse_rows([l.split("\t") for l in lines])
    return parse_rows([[l] for l in lines])


def parse_file(path):
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        rows = []
        for ws in load_workbook(path, data_only=True).worksheets:
            for row in ws.iter_rows():
                # Ô chứa hyperlink dạng chữ "Xem video" thì lấy địa chỉ thật.
                rows.append([c.hyperlink.target if c.hyperlink and c.hyperlink.target
                             else c.value for c in row])
        return parse_rows(rows)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".csv":
        return parse_rows(list(csv.reader(io.StringIO(text))))
    return parse_text(text)


def _engagement(row):
    values = [row[k] for k in ("likes", "comments", "shares", "saves") if row[k] is not None]
    return sum(values) if values else None


def collect(items, progress=None):
    def one(item):
        row = stats.fetch(item["url"])
        manual = [k for k in stats.METRICS if k in item]
        for k in manual:
            row[k] = item[k]
        if manual:
            row["note"] = "; ".join(filter(None, [row["note"], "Nhập tay: " + ", ".join(manual)]))
            row["error"] = None
        row["name"] = item.get("name") or row["author"]
        row["cost"] = item.get("cost")
        ok = not row["error"]
        row["engagement"] = _engagement(row) if ok else None
        views = row["views"]
        row["er"] = (row["engagement"] / views
                     if views and row["engagement"] is not None else None)
        row["cpv"] = row["cost"] / views if ok and row["cost"] and views else None
        row["cpe"] = (row["cost"] / row["engagement"]
                      if ok and row["cost"] and row["engagement"] else None)
        if progress:
            progress()
        return row

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(one, items))


def _total(rows, label):
    ok = [r for r in rows if not r["error"]]

    def add(key):
        values = [r[key] for r in ok if r[key] is not None]
        return sum(values) if values else None

    out = {"label": label, "clips": len(rows), "ok": len(ok)}
    for k in stats.METRICS + ("engagement", "cost"):
        out[k] = add(k)
    # Tỷ lệ chỉ tính trên các clip có đủ cả tử và mẫu số.
    def ratio(num, den):
        pairs = [(r[num], r[den]) for r in ok if r[num] is not None and r[den]]
        return sum(p[0] for p in pairs) / sum(p[1] for p in pairs) if pairs else None

    out["er"] = ratio("engagement", "views")
    out["cpv"] = ratio("cost", "views")
    out["cpe"] = ratio("cost", "engagement")
    out["avg_views"] = (round(out["views"] / len([r for r in ok if r["views"] is not None]))
                        if out["views"] is not None else None)
    return out


def summarize(rows):
    groups = {}
    for r in rows:
        groups.setdefault(r["platform"], []).append(r)
    by_platform = sorted((_total(v, k) for k, v in groups.items()),
                         key=lambda g: -(g["views"] or 0))
    return {"total": _total(rows, "Tổng"), "platforms": by_platform}


SUMMARY_COLS = [("Nền tảng", "label"), ("Số clip", "clips"), ("Lấy được", "ok"),
                ("View", "views"), ("View TB/clip", "avg_views"), ("Like", "likes"),
                ("Comment", "comments"), ("Share", "shares"), ("Save", "saves"),
                ("Tương tác", "engagement"), ("Tỷ lệ tương tác", "er"),
                ("Chi phí", "cost"), ("Chi phí/view", "cpv"), ("Chi phí/tương tác", "cpe")]
DETAIL_COLS = [("Nền tảng", "platform"), ("KOL/Kênh", "name"), ("Tiêu đề", "title"),
               ("Ngày đăng", "date"), ("View", "views"), ("Like", "likes"),
               ("Comment", "comments"), ("Share", "shares"), ("Save", "saves"),
               ("Tương tác", "engagement"), ("Tỷ lệ tương tác", "er"), ("Chi phí", "cost"),
               ("Chi phí/view", "cpv"), ("Chi phí/tương tác", "cpe"), ("Link", "url"),
               ("Ghi chú", "note")]


def _sheet(ws, cols, rows):
    ws.append([title for title, _ in cols])
    for row in rows:
        ws.append([row.get(key) for _, key in cols])
    for i, (title, key) in enumerate(cols, 1):
        letter = get_column_letter(i)
        ws.column_dimensions[letter].width = {"title": 48, "url": 48, "name": 24, "note": 30,
                                              "error": 70}.get(key, 15)
        for cell in ws[letter][1:]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # tiêu đề bắt đầu bằng "=" không được thành công thức
            if key == "er":
                cell.number_format = "0.00%"
            elif key in ("cpv", "cpe"):
                cell.number_format = "#,##0.00"
            elif key in stats.METRICS + ("engagement", "cost", "avg_views"):
                cell.number_format = "#,##0"
            elif key == "url":
                cell.hyperlink = cell.value
                cell.style = "Hyperlink"
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A5F")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "B2"


def export_excel(rows, summary):
    OUT_DIR.mkdir(exist_ok=True)
    wb = Workbook()
    wb.active.title = "Tổng quan"
    _sheet(wb.active, SUMMARY_COLS, summary["platforms"] + [summary["total"]])
    for cell in wb.active[wb.active.max_row]:
        cell.font = Font(bold=True)
    ok = sorted((r for r in rows if not r["error"]), key=lambda r: -(r["views"] or 0))
    _sheet(wb.create_sheet("Chi tiết"), DETAIL_COLS, ok)
    failed = [r for r in rows if r["error"]]
    if failed:
        _sheet(wb.create_sheet("Lỗi"), [("Nền tảng", "platform"), ("KOL/Kênh", "name"),
                                        ("Link", "url"), ("Lý do", "error")], failed)
    path = OUT_DIR / f"booking-report-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}.xlsx"
    wb.save(path)
    return path


def main():
    if len(sys.argv) != 2:
        sys.exit("Dùng: report.py <file .xlsx | .csv | .txt chứa link>")
    items = parse_file(sys.argv[1])
    if not items:
        sys.exit("Không tìm thấy link nào trong file")
    print(f"Đang lấy số liệu {len(items)} link...")
    rows = collect(items, progress=lambda: print(".", end="", flush=True))
    summary = summarize(rows)
    print()
    for g in summary["platforms"] + [summary["total"]]:
        print(f"{g['label']:10} {g['ok']}/{g['clips']} clip  view={g['views']}  "
              f"comment={g['comments']}  share={g['shares']}")
    for r in rows:
        if r["error"]:
            print("LỖI", r["url"], "-", r["error"])
    print("Đã lưu:", export_excel(rows, summary))


if __name__ == "__main__":
    main()
