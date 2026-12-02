#!/usr/bin/env bash
# Kodni yangilash: ./update.sh
set -euo pipefail
cd "$(dirname "$0")"
git pull --ff-only
sudo docker compose up -d --build
sudo docker compose logs --tail 20 bot
