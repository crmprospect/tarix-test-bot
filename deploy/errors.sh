#!/usr/bin/env bash
# Oxirgi ogohlantirish/xatolar va tuzish jarayoni: bash deploy/errors.sh [soat]
cd "$(dirname "$0")/.."
H=${1:-6}
sudo docker compose logs --since ${H}h bot 2>&1 | grep -E "WARN|ERROR|xato|Error|engine|Traceback|File \"/app" | grep -v Future \
  | sed -E 's/^tarix-test-bot +\| //; s/^2026-[0-9-]+ //' | cut -c1-170 | tail -${2:-40}
