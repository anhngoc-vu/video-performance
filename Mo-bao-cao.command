#!/bin/zsh
# Nhấp đúp để mở tool. Lần đầu (hoặc khi xoá .venv) sẽ tự cài thư viện.
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
exec .venv/bin/python app.py
