"""Lấy số liệu công khai của video YouTube / TikTok / Facebook."""
import html
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse

import yt_dlp
from curl_cffi import requests

METRICS = ("views", "likes", "comments", "shares", "saves")


def platform_of(url):
    host = (urlparse(url).hostname or "").lower()
    for name, domains in (
        ("YouTube", ("youtube.com", "youtu.be")),
        ("TikTok", ("tiktok.com",)),
        ("Facebook", ("facebook.com", "fb.watch", "fb.com")),
    ):
        if any(host == d or host.endswith("." + d) for d in domains):
            return name
    return None


class _Quiet:
    def debug(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def _ytdlp(url):
    opts = {"quiet": True, "skip_download": True, "noplaylist": True,
            "ignore_no_formats_error": True, "socket_timeout": 30, "logger": _Quiet(),
            # Không cho extractor chung: link lạ không được dẫn máy chủ đi nơi khác.
            "allowed_extractors": ["youtube", "tiktok", r"vm\.tiktok"]}
    with yt_dlp.YoutubeDL(opts) as ydl:
        d = ydl.extract_info(url, download=False, process=False)
        # Link rút gọn (vt.tiktok.com) trả về địa chỉ thật, đọc tiếp địa chỉ đó.
        for _ in range(3):
            if d.get("_type") not in ("url", "url_transparent"):
                break
            d = ydl.extract_info(d["url"], download=False, process=False)
    if d.get("_type") in ("playlist", "multi_video"):
        raise ValueError("Link là kênh/playlist, cần link của từng video")
    date = d.get("upload_date")
    if not date and d.get("timestamp"):
        date = datetime.fromtimestamp(d["timestamp"]).strftime("%Y%m%d")
    return {
        "title": d.get("title"),
        "author": d.get("channel") or d.get("uploader"),
        "date": f"{date[:4]}-{date[4:6]}-{date[6:]}" if date else None,
        "views": d.get("view_count"),
        "likes": d.get("like_count"),
        "comments": d.get("comment_count"),
        "shares": d.get("repost_count"),
        "saves": d.get("save_count"),
    }


def _short_number(text):
    """'9.9K' -> 9900, '1,234' -> 1234"""
    m = re.fullmatch(r"([\d.,]+)\s*([KMB]?)", text.strip(), re.I)
    if not m:
        return None
    num, unit = m.group(1), m.group(2).upper()
    if unit:
        return round(float(num.replace(",", ".")) * {"K": 1e3, "M": 1e6, "B": 1e9}[unit])
    return int(re.sub(r"[.,]", "", num))


def _meta(page, name):
    m = re.search(r'<meta (?:property|name)="%s" content="([^"]*)"' % name, page)
    return html.unescape(m.group(1)) if m else ""


def _reel_block(page, title_likes):
    """Trang reel chứa số liệu của cả các reel gợi ý, thứ tự thay đổi mỗi lần tải.

    Chỉ nhận khối duy nhất có số reaction khớp tiêu đề trang. Không chắc thì trả None, không đoán.
    """
    blocks = list(re.finditer(
        r'"total_comment_count":(\d+),"cross_universe_feedback_info":\{[^{}]*\},'
        r'"share_count_reduced":"([^"]*)"', page))
    found = []
    for i, m in enumerate(blocks):
        end = blocks[i + 1].start() if i + 1 < len(blocks) else len(page)
        segment = page[m.end():min(end, m.end() + 12000)]
        likers = re.search(r'"likers":\{"count":(\d+)\}', segment)
        data = (int(m.group(1)), _short_number(m.group(2)),
                int(likers.group(1)) if likers else None,
                bool(re.search(r"[KMB]", m.group(2))))
        found.append(data)
    if title_likes is None:
        return None
    # Ưu tiên khớp chính xác; số từ 1.000 trở lên bị làm tròn nên cho phép lệch.
    for slack in (0, title_likes * 0.06 if title_likes >= 1000 else 1):
        match = {d for d in found if d[2] is not None and abs(d[2] - title_likes) <= slack}
        if match:
            return match.pop() if len(match) == 1 else None
    return None


def parse_facebook(page, final_url):
    og = _meta(page, "og:title")
    m = re.search(r"/(?:reel|videos(?:/[^/?]+)?)/(\d+)|[?&]v=(\d+)", final_url)
    video_id = (m.group(1) or m.group(2)) if m else None
    if "/login" in final_url or not video_id:
        raise ValueError("Facebook không cho xem công khai, hoặc đây không phải link video/reel")

    out = dict.fromkeys(("title", "author", "date") + METRICS)
    approx = []
    head = {}
    for num, kind in re.findall(r"([\d.,]+[KMB]?)\s+(views|reactions)", og.split("|")[0]):
        head[kind] = _short_number(num)

    # Trang video: số chính xác nằm ngay cạnh id của video đang xem.
    exact = re.search(
        r'"associated_video":\{[^{}]*?"id":"%s"\},"video_view_count":(\d+)' % video_id, page)
    if exact:
        out["views"] = int(exact.group(1))
        before = page[max(0, exact.start() - 6000):exact.start()]
        c = re.findall(r'"total_comment_count":(\d+)', before)
        if c:
            out["comments"] = int(c[-1])
        r = re.findall(r'"reaction_count":\{"count":(\d+)', before)
        if r:
            out["likes"] = int(r[-1])
    else:
        block = _reel_block(page, head.get("reactions"))
        if block:
            out["comments"], out["shares"], out["likes"] = block[:3]
            if block[3]:
                approx.append("share")

    if out["views"] is None and head.get("views") is not None:
        out["views"] = head["views"]
        if head["views"] >= 1000:
            approx.append("view")
    if out["likes"] is None and head.get("reactions") is not None:
        out["likes"] = head["reactions"]
        if head["reactions"] >= 1000:
            approx.append("like")

    if all(out[k] is None for k in METRICS):
        raise ValueError("Không đọc được số liệu (video riêng tư, trong group kín, hoặc đã xoá)")

    out["title"] = _meta(page, "og:description") or _meta(page, "description") or None
    parts = [p.strip() for p in og.split(" | ")]
    if len(parts) > 1 and parts[-1] != "Facebook":
        out["author"] = parts[-1]
    t = re.search(r'"publish_time":(\d{9,})', page) if exact else None
    t = t or re.search(r'"creation_time":"?(\d{9,})', page)
    if t:
        out["date"] = datetime.fromtimestamp(int(t.group(1))).strftime("%Y-%m-%d")
    if approx:
        out["note"] = "Số làm tròn: " + ", ".join(approx)
    return out


def _facebook(url):
    # Tự đi theo từng bước chuyển hướng để không bao giờ gọi ra ngoài Facebook.
    for _ in range(6):
        if platform_of(url) != "Facebook" or urlparse(url).scheme not in ("http", "https"):
            raise ValueError("Link chuyển hướng ra ngoài Facebook")
        r = requests.get(url, impersonate="chrome", timeout=40, allow_redirects=False,
                         headers={"Accept-Language": "en-US,en;q=0.9"})
        if r.status_code not in (301, 302, 303, 307, 308):
            r.raise_for_status()
            return parse_facebook(r.text, url)
        url = urljoin(url, r.headers["location"])
    raise ValueError("Link chuyển hướng quá nhiều lần")


def fetch(url):
    """Trả về dict số liệu; lỗi được ghi vào 'error', không ném ra ngoài."""
    row = dict.fromkeys(("title", "author", "date", "note", "error") + METRICS)
    row.update(url=url, platform=platform_of(url) or "Khác")
    try:
        if row["platform"] == "Khác":
            raise ValueError("Chỉ hỗ trợ YouTube, TikTok, Facebook")
        if row["platform"] == "Facebook":
            data = _facebook(url)
        else:
            data = _ytdlp(url.replace("/photo/", "/video/") if row["platform"] == "TikTok" else url)
        row.update({k: v for k, v in data.items() if v is not None})
    except Exception as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
        row["error"] = re.sub(r"^ERROR:\s*", "", msg)[:300]
    return row
