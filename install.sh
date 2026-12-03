#!/usr/bin/env bash
# Tarix test bot — serverga o‘rnatish (Ubuntu 22.04 / 24.04, Oracle Cloud, istalgan VPS).
# Ishlatish:  curl -fsSL https://raw.githubusercontent.com/crmprospect/tarix-test-bot/main/install.sh | bash
set -euo pipefail

REPO="${REPO:-https://github.com/crmprospect/tarix-test-bot.git}"
DIR="${DIR:-$HOME/tarix-test-bot}"
say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

say "1/6. Tizim paketlari"
if command -v apt-get >/dev/null 2>&1; then
  $SUDO apt-get update -y -qq
  $SUDO apt-get install -y -qq git curl ca-certificates >/dev/null
  PKG=apt
else
  $SUDO dnf install -y -q git curl ca-certificates dnf-plugins-core >/dev/null
  PKG=dnf
fi

say "2/6. Docker"
if ! command -v docker >/dev/null 2>&1; then
  if [ "$PKG" = apt ]; then
    curl -fsSL https://get.docker.com | $SUDO sh
  else
    # Oracle Linux / RHEL
    $SUDO dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
    $SUDO dnf remove -y -q podman-docker buildah >/dev/null 2>&1 || true
    $SUDO dnf install -y -q docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-buildx-plugin
  fi
fi
$SUDO systemctl enable --now docker >/dev/null 2>&1 || true
DOCKER="$SUDO docker"

say "3/6. Xotira (RAM kichik bo‘lsa swap qo‘shiladi)"
MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$MEM_MB" -lt 3000 ] && ! swapon --show | grep -q .; then
  $SUDO fallocate -l 3G /swapfile || $SUDO dd if=/dev/zero of=/swapfile bs=1M count=3072
  $SUDO chmod 600 /swapfile && $SUDO mkswap /swapfile >/dev/null && $SUDO swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | $SUDO tee -a /etc/fstab >/dev/null
  echo "Swap 3 GB qo‘shildi (RAM: ${MEM_MB} MB)."
else
  echo "RAM: ${MEM_MB} MB — yetarli."
fi

say "4/6. Bot kodi"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  git clone "$REPO" "$DIR"
fi
cd "$DIR"
mkdir -p data/inbox
$SUDO chown -R 1000:1000 data

say "5/6. Sozlamalar (.env)"
esc() { printf '%s' "$1" | sed -e 's/[\/&|]/\\&/g'; }
setv() { if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$(esc "$2")|" .env; else echo "$1=$2" >> .env; fi; }
if [ ! -f .env ]; then
  cp .env.example .env
  if [ -n "${BOT_TOKEN:-}" ] && { [ -n "${OPENAI_API_KEY:-}" ] || [ -n "${ANTHROPIC_API_KEY:-}" ]; } && [ -n "${ADMIN_IDS:-}" ]; then
    echo "Kalitlar muhit o‘zgaruvchilaridan olindi."
    setv BOT_TOKEN "$BOT_TOKEN"; setv ADMIN_IDS "$ADMIN_IDS"
    if [ -n "${OPENAI_API_KEY:-}" ] && [ "${LLM_PROVIDER:-openai}" = openai ]; then
      setv LLM_PROVIDER openai; setv OPENAI_API_KEY "$OPENAI_API_KEY"
      setv PRICE_INPUT_PER_MTOK "${PRICE_INPUT_PER_MTOK:-1.25}"; setv PRICE_OUTPUT_PER_MTOK "${PRICE_OUTPUT_PER_MTOK:-10}"
    else
      setv ANTHROPIC_API_KEY "$ANTHROPIC_API_KEY"
    fi
  else
    echo "Kalitlar faqat shu serverdagi .env fayliga yoziladi va hech qayerga yuborilmaydi."
    echo "(Yozayotganingiz ekranda ko‘rinmaydi — bu normal. Joylashtirib Enter bosing.)"
    read -r -s -p "BOT_TOKEN (BotFather bergan token): " BT < /dev/tty; echo
    echo "Qaysi AI ishlatiladi?  1) Claude (Anthropic)   2) OpenAI (ChatGPT)"
    read -r -p "Raqamni yozing [1/2]: " PR < /dev/tty
    if [ "${PR:-1}" = "2" ]; then
      read -r -s -p "OPENAI_API_KEY (platform.openai.com -> API keys): " AK < /dev/tty; echo
      setv LLM_PROVIDER openai; setv OPENAI_API_KEY "$AK"
      setv PRICE_INPUT_PER_MTOK 1.25; setv PRICE_OUTPUT_PER_MTOK 10
    else
      read -r -s -p "ANTHROPIC_API_KEY (Claude API kaliti): " AK < /dev/tty; echo
      setv ANTHROPIC_API_KEY "$AK"
    fi
    read -r -p "ADMIN_IDS (Telegram ID ingiz; bir nechta bo‘lsa vergul bilan): " AI < /dev/tty
    setv BOT_TOKEN "$BT"; setv ADMIN_IDS "$AI"
    unset BT AK
  fi
  chmod 600 .env
else
  echo ".env allaqachon bor — o‘zgartirilmadi (tahrirlash: nano $DIR/.env)."
fi

say "6/6. Ishga tushirish (birinchi marta 5–15 daqiqa)"
$DOCKER compose up -d --build
sleep 15
$DOCKER compose exec -T bot python -m bot.selfcheck || true
$DOCKER compose ps
echo
$DOCKER compose logs --tail 20 bot || true

cat <<MSG

✅ Tayyor! Telegramda botingizga /start yozing.
   Loglar:          cd $DIR && sudo docker compose logs -f --tail 50
   Yangilash:       cd $DIR && ./update.sh
   Qayta ishga tushirish: cd $DIR && sudo docker compose restart
   Sozlamalar:      nano $DIR/.env   (keyin: sudo docker compose up -d)
MSG
