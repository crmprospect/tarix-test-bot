#!/usr/bin/env bash
# Oracle Cloud Shell ichida ishga tushiriladi: bot uchun bepul A1 server yaratadi va botni o‘rnatadi.
#   curl -fsSL https://raw.githubusercontent.com/crmprospect/tarix-test-bot/main/deploy/oci_create.sh | bash
set -euo pipefail
NAME="${NAME:-tarix-test-bot}"; OCPUS="${OCPUS:-2}"; MEM="${MEM:-12}"
C="${OCI_TENANCY:?Bu skript Oracle Cloud Shell ichida ishlatiladi}"
KEY="$HOME/.ssh/tarixbot"
say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

[ -f "$KEY" ] || ssh-keygen -q -t rsa -b 4096 -N "" -f "$KEY"

ID=$(oci compute instance list -c "$C" --display-name "$NAME" --lifecycle-state RUNNING --query 'data[0].id' --raw-output 2>/dev/null || true)
if [ -z "$ID" ] || [ "$ID" = "null" ]; then
  say "Server parametrlari aniqlanmoqda"
  AD=$(oci iam availability-domain list -c "$C" --query 'data[0].name' --raw-output)
  SUB=""
  for i in $(oci compute instance list -c "$C" --lifecycle-state RUNNING --query 'data[].id' --raw-output | tr -d '[]",'); do
    SUB=$(oci compute instance list-vnics --instance-id "$i" --query 'data[0]."subnet-id"' --raw-output 2>/dev/null || true)
    [ -n "$SUB" ] && [ "$SUB" != "null" ] && break
  done
  [ -n "$SUB" ] || { echo "Subnet topilmadi"; exit 1; }
  IMG=$(oci compute image list -c "$C" --operating-system "Canonical Ubuntu" --operating-system-version "22.04" \
        --shape VM.Standard.A1.Flex --sort-by TIMECREATED --sort-order DESC --query 'data[0].id' --raw-output)
  for spec in "$OCPUS:$MEM" "1:6"; do
    o=${spec%%:*}; m=${spec##*:}
    say "Server yaratilmoqda: VM.Standard.A1.Flex, $o OCPU, $m GB (bepul) — 2–5 daqiqa"
    if ID=$(oci compute instance launch -c "$C" --availability-domain "$AD" --shape VM.Standard.A1.Flex \
          --shape-config "{\"ocpus\":$o,\"memoryInGBs\":$m}" --image-id "$IMG" --subnet-id "$SUB" \
          --assign-public-ip true --display-name "$NAME" --ssh-authorized-keys-file "$KEY.pub" \
          --boot-volume-size-in-gbs 50 --wait-for-state RUNNING --query 'data.id' --raw-output 2>/tmp/oci_err); then
      break
    fi
    ID=""; grep -h '"message"\|"code"' /tmp/oci_err || tail -3 /tmp/oci_err
    echo "60 soniya kutib, kichikroq variant sinab ko‘riladi…"; sleep 60
  done
  [ -n "$ID" ] || { echo "Server yaratilmadi (Oracle da bo‘sh joy yo‘q bo‘lishi mumkin). Keyinroq qayta urinib ko‘ring."; exit 1; }
fi
IP=$(oci compute instance list-vnics --instance-id "$ID" --query 'data[0]."public-ip"' --raw-output)
say "Server tayyor: $IP. SSH kutilmoqda"
for k in $(seq 1 60); do
  ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 -o BatchMode=yes -i "$KEY" ubuntu@"$IP" true 2>/dev/null && break
  sleep 5
done
echo "$IP" > "$HOME/tarixbot_ip.txt"
say "Bot o‘rnatilmoqda (kalitlarni so‘raganda o‘zingiz kiritasiz)"
ssh -t -o StrictHostKeyChecking=accept-new -i "$KEY" ubuntu@"$IP" \
  'curl -fsSL https://raw.githubusercontent.com/crmprospect/tarix-test-bot/main/install.sh | bash' < /dev/tty
