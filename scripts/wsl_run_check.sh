#!/usr/bin/env bash
# Dev check (not part of the bot): run `python -m bot` for 45 s against the real emulator, send
# SIGINT, and show how it exited. Run from WSL:  bash scripts/wsl_run_check.sh
cd "$(dirname "$0")/.."
rm -rf /tmp/yl && mkdir /tmp/yl
start=$(date +%s)
timeout -s INT 45 env PYTHONPATH=. /opt/ygvenv/bin/python -m bot \
  --config config/bot.run.local.yaml --log-dir /tmp/yl/logs --capture-dir /tmp/yl/cap
code=$?
echo "exit=$code after $(( $(date +%s) - start ))s (timeout itself returns 124 if it had to kill)"
echo "--- log tail"
tail -n 14 /tmp/yl/logs/bot.log
