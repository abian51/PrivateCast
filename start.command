#!/bin/sh
cd "$(dirname "$0")" || exit 1
echo "PrivateCast - keep this window open"
if [ -x ".venv/bin/python" ]; then
  ".venv/bin/python" app.py
else
  python3 app.py
fi
echo
echo "PrivateCast has stopped."
printf "Press Enter to close this window..."
read -r _
