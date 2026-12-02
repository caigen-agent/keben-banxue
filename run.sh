#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
. .venv/bin/activate

# 有些 venv（如 uv 创建）默认不带 pip；依赖齐了就不必装。
if ! python -c "import fastapi, uvicorn, httpx, fitz" >/dev/null 2>&1; then
  if ! python -m pip --version >/dev/null 2>&1; then
    python -m ensurepip --upgrade
  fi
  python -m pip install -q -r requirements.txt
fi

PORT="${PORT:-8000}"
while lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN >/dev/null 2>&1; do
  echo "端口 ${PORT} 已被占用，换下一个。"
  PORT=$((PORT + 1))
done
echo "课本伴学已启动：http://127.0.0.1:${PORT}"
exec uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
