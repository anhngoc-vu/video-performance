#!/bin/zsh
# Chạy khi YouTube/TikTok đổi cấu trúc làm tool không lấy được số.
cd "$(dirname "$0")"
.venv/bin/pip install -U -r requirements.txt
