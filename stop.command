#!/bin/sh
PORTS="8443 8765"
FOUND=0
for PORT in $PORTS; do
  PIDS=$(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null)
  if [ -n "$PIDS" ]; then
    FOUND=1
    for PID in $PIDS; do
      NAME=$(ps -p "$PID" -o comm= 2>/dev/null)
      echo "Stopping PID $PID ($NAME) on PrivateCast port $PORT..."
      kill "$PID" 2>/dev/null || true
    done
  fi
done
if [ "$FOUND" -eq 0 ]; then
  echo "PrivateCast is not running; ports 8443 and 8765 are free."
fi
echo
echo "PrivateCast stop operation finished."
printf "Press Enter to close this window..."
read -r _
