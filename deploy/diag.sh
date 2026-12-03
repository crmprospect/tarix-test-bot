#!/usr/bin/env bash
# Bot holatini ko‘rish (kalitlar chiqmaydi): bash deploy/diag.sh
cd "$(dirname "$0")/.."
echo "== Konteyner"; sudo docker compose ps --format '{{.Name}} {{.Status}}'
echo "== Xatolar (oxirgi 8)"; sudo docker compose logs bot 2>&1 | grep -E "ERROR|Traceback|Error:|xato" | grep -v FutureWarning | tail -8 | cut -c1-220
echo "== Baza"; sudo docker compose exec -T bot python - <<'PY'
from db.database import DB
d = DB("/app/data/bot.db")
for r in d.q("SELECT id,grade,subject,edition_year,status,pages_count,ocr_pages FROM textbooks"):
    n = d.val("SELECT COUNT(*) FROM topics WHERE textbook_id=?", (r[0],), 0)
    f = d.val("SELECT COUNT(*) FROM facts f JOIN topics t ON t.id=f.topic_id WHERE t.textbook_id=?", (r[0],), 0)
    print(tuple(r), "mavzu:", n, "fakt:", f)
print("jobs:", [tuple(r) for r in d.q("SELECT id,kind,state FROM jobs ORDER BY id DESC LIMIT 5")])
print("tests:", d.val("SELECT COUNT(*) FROM tests", (), 0), "usage $:", round(d.val("SELECT SUM(cost_usd) FROM usage_log", (), 0) or 0, 3))
PY
echo "== Inbox"; ls data/inbox; echo "== Uploads"; ls data/uploads 2>/dev/null
