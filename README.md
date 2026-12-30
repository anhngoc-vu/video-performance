# Báo cáo video booking

Dán list link video YouTube, TikTok, Facebook để lấy view, like, comment, share, so sánh theo nền tảng và xuất Excel.

**Dùng ngay trên web:** https://anhngoc-vu.github.io/video-performance/ (không cần đăng nhập; mỗi tab trình duyệt chỉ thấy kết quả của mình).

Phần dưới là cách tự chạy trên máy của bạn, không cần API key.

## Cài đặt (làm một lần)

1. Cài [Python 3.10 trở lên](https://www.python.org/downloads/). Trên Windows nhớ tick **Add Python to PATH**.
2. Trên trang GitHub này, bấm **Code → Download ZIP**, rồi giải nén.

## Mở tool

- **macOS:** nhấp đúp `Mo-bao-cao.command`. Nếu bị chặn: mở **System Settings → Privacy & Security**, bấm **Open Anyway**.
- **Windows:** nhấp đúp `Mo-bao-cao.bat`. Nếu hiện cảnh báo SmartScreen: **More info → Run anyway**.

Lần đầu tool tự cài thư viện (cần mạng), sau đó trình duyệt mở `http://127.0.0.1:8799`. Đóng cửa sổ dòng lệnh để tắt.

## Sử dụng

1. Dán link (mỗi dòng một link), hoặc copy bảng từ Excel / Google Sheets có cột `KOL | Link | Chi phí`, hoặc chọn file `.xlsx` / `.csv` / `.txt`.
2. Bấm **Phân tích**.
3. Bấm **Tải báo cáo Excel**.

Cột tuỳ chọn `View`, `Like`, `Comment`, `Share` dùng để nhập tay số liệu KOL gửi.

## Giới hạn

- Số liệu là công khai, tại thời điểm chạy.
- YouTube không công khai số share.
- Facebook: chỉ video/reel công khai; view của reel thường là số làm tròn; có thể thiếu khi Facebook đổi trang.
- Ô `—` nghĩa là không có số, không phải bằng 0.
- Nếu YouTube/TikTok ngừng trả số: chạy `Cap-nhat.command` (macOS), hoặc xoá thư mục `.venv` rồi mở lại (Windows).
