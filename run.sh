#!/usr/bin/env bash
# اجرای سامانه کنترل تردد پارکینگ — لینوکس / مک
# بار اول: محیط مجازی می‌سازد و پیش‌نیازها را نصب می‌کند. بارهای بعد: فقط اجرا.
set -u
cd "$(dirname "$0")"

PORT="${PORT:-8000}"
export YOLO_CONFIG_DIR="${YOLO_CONFIG_DIR:-/tmp/Ultralytics}"

# ۱) پیدا کردن پایتون ۳.۱۰ یا بالاتر
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "پایتون ۳.۱۰ یا بالاتر پیدا نشد. از https://www.python.org/downloads/ نصب کنید."
  exit 1
fi
echo "پایتون: $($PY --version)"

# ۲) محیط مجازی
if [ ! -x ".venv/bin/python" ]; then
  echo "[۱/۳] ساخت محیط مجازی در .venv ..."
  "$PY" -m venv .venv || { echo "ساخت محیط مجازی ناموفق بود."; exit 1; }
fi
VPY=".venv/bin/python"

# ۳) نصب پیش‌نیازها (فقط بار اول)
if ! "$VPY" -c 'import uvicorn, fastapi, cv2, torch, ultralytics' >/dev/null 2>&1; then
  echo "[۲/۳] نصب پیش‌نیازها — فقط بار اول، حدود ۴۰۰ مگابایت، ۵ تا ۱۵ دقیقه ..."
  "$VPY" -m pip install --upgrade pip setuptools wheel
  echo "      گام ۱ از ۲: PyTorch نسخه CPU (سبک‌تر و سریع‌تر) ..."
  "$VPY" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu || true
  echo "      گام ۲ از ۲: بقیه بسته‌ها ..."
  "$VPY" -m pip install -r requirements.txt || { echo "نصب ناموفق بود."; exit 1; }
else
  echo "[۲/۳] پیش‌نیازها از قبل نصب شده‌اند."
fi

# ۴) اجرا
echo "[۳/۳] اجرای سرور روی http://localhost:$PORT — برای توقف Ctrl+C را بزنید."
exec "$VPY" -m uvicorn server:app --host 0.0.0.0 --port "$PORT"
