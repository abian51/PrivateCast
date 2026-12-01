#!/bin/sh
set -eu
base=http://127.0.0.1:8765
config=$(/usr/bin/curl -fsS --noproxy '*' --max-time 3 "$base/api/host-config")
token=$(printf '%s' "$config" | /usr/bin/plutil -extract token raw -o - -)
printf '{"token":"%s"}' "$token" |
  /usr/bin/curl -fsS --noproxy '*' --max-time 3 -H 'Content-Type: application/json' \
    --data-binary @- "$base/api/shutdown"
printf '\n已请求房主程序退出。\n'
