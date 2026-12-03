#!/usr/bin/env bash
# Avtomatik yangilashni yoqish (serverda bir marta): bash deploy/install_autoupdate.sh
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
chmod +x "$DIR/deploy/autoupdate.sh"
sudo tee /etc/systemd/system/tarix-autoupdate.service >/dev/null <<UNIT
[Unit]
Description=Tarix test bot: GitHub dan avtomatik yangilash
After=network-online.target docker.service

[Service]
Type=oneshot
User=$(id -un)
WorkingDirectory=$DIR
ExecStart=/bin/bash $DIR/deploy/autoupdate.sh
UNIT
sudo tee /etc/systemd/system/tarix-autoupdate.timer >/dev/null <<UNIT
[Unit]
Description=Tarix test bot: har 3 daqiqada yangilanishni tekshirish

[Timer]
OnBootSec=2min
OnUnitActiveSec=3min

[Install]
WantedBy=timers.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now tarix-autoupdate.timer
systemctl list-timers tarix-autoupdate.timer --no-pager | head -3
echo "Avtomatik yangilash yoqildi."
