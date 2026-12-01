#!/bin/sh
cd "$(dirname "$0")" || exit 1
status=0
if [ -x dist/PrivateCast ]; then
  ./dist/PrivateCast || status=$?
elif [ -x .venv/bin/python ]; then
  .venv/bin/python app.py || status=$?
else
  echo "请先按 README.md 安装 Python 环境和依赖。"
  status=1
fi
printf '\n按回车关闭窗口…'
read -r unused
exit "$status"
