"""Web app đo video booking.

Chạy trên máy: mở http://127.0.0.1:8799, không cần mật khẩu.
Chạy trên máy chủ: đặt biến môi trường APP_PASSWORD, PUBLIC_HOST, ALLOWED_ORIGINS
(và BIND=0.0.0.0 khi chạy trong container). Máy chủ cần có HTTPS đứng trước.
"""
import hmac
import json
import os
import tempfile
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import urlopen

import report

BIND = os.environ.get("BIND", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8799"))
PASSWORD = os.environ.get("APP_PASSWORD", "")
PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "")
ORIGIN = f"http://127.0.0.1:{PORT}"
HOSTS = {f"127.0.0.1:{PORT}", PUBLIC_HOST} - {""}
ORIGINS = {ORIGIN, *filter(None, os.environ.get("ALLOWED_ORIGINS", "").split(","))}
if PUBLIC_HOST:
    ORIGINS.add(f"https://{PUBLIC_HOST}")
BASE = Path(__file__).parent

MAX_LINKS = 200
MAX_RUNNING = 3
KEEP_SECONDS = 24 * 3600
jobs = {}
failures = {}  # IP -> [thời điểm nhập sai mật khẩu]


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


def cleanup():
    limit = time.time() - KEEP_SECONDS
    for job_id, job in list(jobs.items()):
        if job["started"] < limit:
            jobs.pop(job_id, None)
    if PASSWORD and report.OUT_DIR.is_dir():
        for f in report.OUT_DIR.glob("booking-report-*.xlsx"):
            if f.stat().st_mtime < limit:
                f.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    timeout = 60

    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        # Chặn trang web khác trong trình duyệt gọi vào tool.
        if self.headers.get("Host") not in HOSTS:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in ORIGINS

    def signed_in(self):
        """Kiểm tra mật khẩu; tự gửi lỗi nếu không đạt."""
        if not PASSWORD:
            return True
        forwarded = self.headers.get("X-Forwarded-For", "")
        ip = forwarded.split(",")[-1].strip() or self.client_address[0]
        recent = [t for t in failures.get(ip, []) if t > time.time() - 600]
        if len(recent) >= 10:
            self.send(429, {"error": "Nhập sai quá nhiều lần, thử lại sau 10 phút"})
            return False
        given = self.headers.get("Authorization", "").removeprefix("Bearer ")
        # Trình duyệt chỉ gửi được ký tự latin-1 trong header nên so sánh theo byte.
        if hmac.compare_digest(given.encode("latin-1"), PASSWORD.encode()):
            return True
        failures[ip] = recent + [time.time()]
        self.send(401, {"error": "Sai mật khẩu"})
        return False

    def do_OPTIONS(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        self.send(204, b"", headers=[("Access-Control-Allow-Methods", "GET, POST"),
                                     ("Access-Control-Allow-Headers", "Authorization"),
                                     ("Access-Control-Max-Age", "86400")])

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        url = urlparse(self.path)
        if url.path == "/":
            return self.send(200, (BASE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/config":
            return self.send(200, {"password": bool(PASSWORD)})
        if not self.signed_in():
            return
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
        if not self.allowed():
            return self.send(403, {"error": "forbidden"})
        if not self.signed_in():
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= 10_000_000:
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
        if len(items) > MAX_LINKS:
            return self.send(400, {"error": f"Tối đa {MAX_LINKS} link một lần"})
        cleanup()
        if sum("file" not in j and "error" not in j for j in list(jobs.values())) >= MAX_RUNNING:
            return self.send(429, {"error": "Tool đang bận, thử lại sau vài phút"})
        job_id = uuid.uuid4().hex
        jobs[job_id] = {"done": 0, "total": len(items), "started": time.time()}
        threading.Thread(target=run, args=(jobs[job_id], items), daemon=True).start()
        self.send(200, {"id": job_id, "total": len(items)})


def main():
    if BIND != "127.0.0.1" and not PASSWORD:
        raise SystemExit("Mở ra ngoài máy thì bắt buộc đặt APP_PASSWORD.")
    try:
        server = ThreadingHTTPServer((BIND, PORT), Handler)
    except OSError:
        # Cổng bận: nếu đúng là tool này thì mở lại, không thì báo lỗi.
        try:
            with urlopen(ORIGIN, timeout=3) as r:
                ours = "Báo cáo video booking" in r.read().decode("utf-8", "ignore")
        except OSError:
            ours = False
        if not ours:
            raise SystemExit(f"Cổng {PORT} đang bị ứng dụng khác dùng, đặt biến PORT khác.")
        print("Tool đang chạy sẵn, mở trình duyệt.")
        webbrowser.open(ORIGIN)
        return
    print(f"Tool đang chạy tại {ORIGIN} — đóng cửa sổ này để tắt.")
    if not PASSWORD and "NO_BROWSER" not in os.environ:
        threading.Timer(0.5, webbrowser.open, [ORIGIN]).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
