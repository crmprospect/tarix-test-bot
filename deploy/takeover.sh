#!/usr/bin/env bash
# Eski botni to‘xtatib, uning Telegram tokeni va OpenAI kalitini tarix test botiga ko‘chiradi, so‘ng o‘rnatadi.
# Serverning o‘zida ishlatiladi:
#   curl -fsSL https://raw.githubusercontent.com/crmprospect/tarix-test-bot/main/deploy/takeover.sh | bash
# Eski fayllar O‘CHIRILMAYDI — faqat eski bot to‘xtatiladi va avtomatik yonishi o‘chiriladi.
set -uo pipefail
say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
mask() { local s="$1"; printf '%s…%s' "${s:0:6}" "${s: -4}"; }
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
OURDIR="$HOME/tarix-test-bot"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT

say "1/4. Serverdagi eski bot qidirilmoqda"
SEARCH="/home /root /opt /srv /var/www /etc/systemd/system"
$SUDO grep -rIl --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=venv --exclude-dir=.venv \
  --exclude-dir=site-packages --exclude-dir=tarix-test-bot -E '[0-9]{8,11}:[A-Za-z0-9_-]{35}|sk-[A-Za-z0-9_-]{20,}' \
  $SEARCH 2>/dev/null | grep -v '/proc/' > "$TMP/files" || true
if command -v docker >/dev/null 2>&1; then
  for c in $($SUDO docker ps -aq 2>/dev/null); do
    $SUDO docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$c" >> "$TMP/dockerenv" 2>/dev/null || true
  done
fi
echo "Kalit topilgan fayllar:"; sed 's/^/  /' "$TMP/files"
cat $(cat "$TMP/files") "$TMP/dockerenv" 2>/dev/null > "$TMP/all" || true
$SUDO cat $(cat "$TMP/files") >> "$TMP/all" 2>/dev/null || true
TG=$(grep -Eoh '[0-9]{8,11}:[A-Za-z0-9_-]{35}' "$TMP/all" | sort | uniq -c | sort -rn | awk 'NR==1{print $2}')
OA=$(grep -Eoh 'sk-[A-Za-z0-9_-]{20,}' "$TMP/all" | sort | uniq -c | sort -rn | awk 'NR==1{print $2}')
AD=$(grep -Ehi '^[[:space:]]*(export[[:space:]]+)?[A-Z_]*(ADMIN|OWNER)[A-Z_]*[[:space:]]*[=:][[:space:]]*["'"'"'\[]?[0-9]{5,}' "$TMP/all" \
     | grep -Eo '[0-9]{5,}' | sort -u | paste -sd, -)
[ -n "$TG" ] && echo "Telegram token: $(mask "$TG")" || echo "Telegram token topilmadi"
[ -n "$OA" ] && echo "OpenAI kaliti:  $(mask "$OA")" || echo "OpenAI kaliti topilmadi"
[ -n "$AD" ] && echo "Admin ID(lar):  $AD" || echo "Admin ID topilmadi"

if [ -z "$TG" ]; then
  read -r -s -p "Telegram bot tokenini kiriting (ekranda ko‘rinmaydi): " TG < /dev/tty; echo
fi
if [ -z "$OA" ]; then
  read -r -s -p "OpenAI kalitini kiriting (ekranda ko‘rinmaydi): " OA < /dev/tty; echo
fi
if [ -z "$AD" ]; then
  echo "Telegram ID ingizni @userinfobot dan bilib olasiz."
  read -r -p "Telegram ID ingiz (bir nechta bo‘lsa vergul bilan): " AD < /dev/tty
fi

say "2/4. Eski bot to‘xtatilmoqda (fayllar o‘chirilmaydi)"
if command -v docker >/dev/null 2>&1; then
  for c in $($SUDO docker ps -q 2>/dev/null); do
    n=$($SUDO docker inspect -f '{{.Name}}' "$c" | tr -d /)
    [ "$n" = "tarix-test-bot" ] && continue
    echo "  docker: $n to‘xtatildi"
    $SUDO docker update --restart=no "$c" >/dev/null 2>&1 || true
    $SUDO docker stop "$c" >/dev/null 2>&1 || true
  done
fi
for f in /etc/systemd/system/*.service; do
  [ -f "$f" ] || continue
  if grep -Eq '^ExecStart=.*(python|node|npm|bot|/home/|/opt/|/srv/)' "$f"; then
    u=$(basename "$f")
    echo "  systemd: $u o‘chirildi"
    $SUDO systemctl disable --now "$u" >/dev/null 2>&1 || true
  fi
done
if command -v pm2 >/dev/null 2>&1; then
  echo "  pm2: barcha jarayonlar to‘xtatildi"
  pm2 stop all >/dev/null 2>&1 || true; pm2 save --force >/dev/null 2>&1 || true
  $SUDO env PATH="$PATH" pm2 stop all >/dev/null 2>&1 || true
fi
( crontab -l 2>/dev/null | grep -q '@reboot' ) && {
  echo "  cron: @reboot qatorlari izohga olindi"
  crontab -l | sed 's/^@reboot/#@reboot/' | crontab -
}
for pid in $(pgrep -f -i 'python|node' 2>/dev/null); do
  cmd=$(tr '\0' ' ' < /proc/$pid/cmdline 2>/dev/null)
  case "$cmd" in *tarix*|*oci*|*dnf*|*yum*|*cloud-init*|*oracle*|*unified-monitoring*) continue;; esac
  if echo "$cmd" | grep -qiE 'bot|main\.py|app\.py|index\.js'; then
    echo "  jarayon to‘xtatildi: ${cmd:0:80}"
    $SUDO kill "$pid" 2>/dev/null || true
  fi
done

say "3/4. Tarix test boti o‘rnatilmoqda"
export BOT_TOKEN="$TG" OPENAI_API_KEY="$OA" ADMIN_IDS="$AD" LLM_PROVIDER=openai
command -v git >/dev/null 2>&1 || { $SUDO dnf install -y -q git 2>/dev/null || $SUDO apt-get install -y -qq git; }
[ -d "$OURDIR/.git" ] && git -C "$OURDIR" pull -q --ff-only || git clone -q https://github.com/crmprospect/tarix-test-bot.git "$OURDIR"
bash "$OURDIR/install.sh"
unset BOT_TOKEN OPENAI_API_KEY TG OA

say "4/4. Tayyor"
echo "Eski bot fayllari joyida qoldi (o‘chirilmadi). Telegramda botga /start yozing."
