"""Giao diện web chạy trên máy: mở http://127.0.0.1:8799"""
import json
import tempfile
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import urlopen

import report

HOST, PORT = "127.0.0.1", 8799
ORIGIN = f"http://{HOST}:{PORT}"
BASE = Path(__file__).parent
jobs = {}


def run(job, items):
    try:
        def tick():
            job["done"] += 1
        rows = report.collect(items, progress=tick)
        summary = report.summarize(rows)
        job.update(rows=rows, summary=summary,
                   file=report.export_excel(rows, summary).name)
    except Exception as e:
        job["error"] = str(e)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        # Chặn trang web khác trong trình duyệt gọi vào tool.
        if self.headers.get("Host") != f"{HOST}:{PORT}":
            return False
        return self.headers.get("Origin") in (None, ORIGIN)

    def do_GET(self):
        if not self.local():
            return self.send(403, {"error": "forbidden"})
        url = urlparse(self.path)
        if url.path == "/":
            return self.send(200, (BASE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/job":
            job = jobs.get(parse_qs(url.query).get("id", [""])[0])
            return self.send(200, job) if job else self.send(404, {"error": "không tìm thấy"})
        if url.path.startswith("/reports/"):
            f = report.OUT_DIR / Path(unquote(url.path)).name
            if f.suffix == ".xlsx" and f.is_file():
                return self.send(200, f.read_bytes(), "application/octet-stream",
                                 [("Content-Disposition", f'attachment; filename="{f.name}"')])
        self.send(404, {"error": "không tìm thấy"})

    def do_POST(self):
        if not self.local():
            return self.send(403, {"error": "forbidden"})
        size = int(self.headers.get("Content-Length") or 0)
        if size > 10_000_000:
            return self.send(413, {"error": "File quá lớn (tối đa 10 MB)"})
        body = self.rfile.read(size)
        url = urlparse(self.path)
        try:
            if url.path == "/run-text":
                items = report.parse_text(body.decode("utf-8"))
            elif url.path == "/run-file":
                suffix = Path(parse_qs(url.query).get("name", ["x.txt"])[0]).suffix.lower()
                if suffix not in (".xlsx", ".xlsm", ".csv", ".txt", ".tsv"):
                    raise ValueError("Chỉ nhận file .xlsx, .csv, .txt")
                with tempfile.TemporaryDirectory() as tmp:
                    f = Path(tmp) / ("list" + suffix)
                    f.write_bytes(body)
                    items = report.parse_file(f)
            else:
                return self.send(404, {"error": "không tìm thấy"})
        except Exception as e:
            return self.send(400, {"error": f"Không đọc được dữ liệu: {e}"})
        if not items:
            return self.send(400, {"error": "Không tìm thấy link nào"})
        job_id = uuid.uuid4().hex
        jobs[job_id] = {"done": 0, "total": len(items)}
        threading.Thread(target=run, args=(jobs[job_id], items), daemon=True).start()
        self.send(200, {"id": job_id, "total": len(items)})


if __name__ == "__main__":
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        # Cổng bận: nếu đúng là tool này thì mở lại, không thì báo lỗi.
        try:
            with urlopen(ORIGIN, timeout=3) as r:
                ours = "Báo cáo video booking" in r.read().decode("utf-8", "ignore")
        except OSError:
            ours = False
        if not ours:
            raise SystemExit(f"Cổng {PORT} đang bị ứng dụng khác dùng, sửa PORT trong app.py.")
        print("Tool đang chạy sẵn, mở trình duyệt.")
        webbrowser.open(ORIGIN)
    else:
        print(f"Tool đang chạy tại {ORIGIN} — đóng cửa sổ này để tắt.")
        if "NO_BROWSER" not in __import__("os").environ:
            threading.Timer(0.5, webbrowser.open, [ORIGIN]).start()
        server.serve_forever()
