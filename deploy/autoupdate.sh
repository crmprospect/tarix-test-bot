#!/usr/bin/env bash
# GitHub dagi main tarmog‘ida yangi o‘zgarish bo‘lsa — botni yangilaydi va adminga Telegramda xabar beradi.
# systemd taymeri har 3 daqiqada ishga tushiradi (deploy/install_autoupdate.sh).
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=data/autoupdate.log
git fetch -q origin main 2>>"$LOG" || exit 0
LOCAL=$(git rev-parse HEAD); REMOTE=$(git rev-parse origin/main)
[ "$LOCAL" = "$REMOTE" ] && exit 0

notify() {
  local tok ids
  tok=$(grep -E '^BOT_TOKEN=' .env | cut -d= -f2-)
  ids=$(grep -E '^ADMIN_IDS=' .env | cut -d= -f2- | tr ',' ' ')
  for id in $ids; do
    curl -s -m 15 -o /dev/null "https://api.telegram.org/bot${tok}/sendMessage" \
      --data-urlencode "chat_id=${id}" --data-urlencode "text=$1" || true
  done
}

echo "$(date -Is) yangilash: ${LOCAL:0:7} -> ${REMOTE:0:7}" >> "$LOG"
MSG=$(git log --format='• %s' "$LOCAL..$REMOTE" | head -5)
if ! git merge -q --ff-only origin/main >>"$LOG" 2>&1; then
  notify "❌ Bot yangilanmadi: serverdagi kod GitHub bilan mos emas (git). Texnik tafsilot: data/autoupdate.log"
  exit 1
fi
CHANGED=$(git diff --name-only "$LOCAL" "$REMOTE")
if ! echo "$CHANGED" | grep -qvE '(\.md$|^tests/|^deploy/)'; then
  echo "$(date -Is) faqat hujjat/test/deploy o‘zgardi — bot qayta ishga tushirilmadi" >> "$LOG"
  notify "ℹ️ GitHub dagi o‘zgarish serverga olindi (${REMOTE:0:7}). Faqat hujjat/test fayllari — bot qayta ishga tushirilmadi.
$MSG"
  exit 0
fi
if ! sudo docker compose up -d --build >>"$LOG" 2>&1; then
  notify "❌ Bot yangilanmadi: Docker yig‘ishda xato. Eski versiya ishlashda davom etadi. Tafsilot: data/autoupdate.log"
  exit 1
fi
sleep 12
if sudo docker compose exec -T bot python -m bot.selfcheck >>"$LOG" 2>&1; then
  notify "✅ Bot yangilandi (${REMOTE:0:7}):
$MSG"
else
  notify "⚠️ Bot yangilandi, lekin o‘zini tekshirish xato berdi. Tafsilot: data/autoupdate.log"
fi
