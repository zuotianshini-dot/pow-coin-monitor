#!/usr/bin/env bash
# Linux / macOS 启动脚本
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then
  exec python3 app.py "$@"
else
  echo "未找到 python3，请先安装 Python 3.9 或更高版本。" >&2
  exit 1
fi
