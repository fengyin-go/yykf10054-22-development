#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
# 预构建镜像可能已装好依赖且 venv 内没有 pip：仅在 pip 可用时同步依赖，
# 否则直接使用现有 .venv 启动（依赖缺失时 uvicorn 会给出明确报错）。
if [ -x .venv/bin/pip ]; then
  .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
