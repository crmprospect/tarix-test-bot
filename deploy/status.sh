#!/usr/bin/env bash
# Qisqa holat: ishlar, testlar, oxirgi loglar. bash deploy/status.sh
cd "$(dirname "$0")/.."
sudo docker compose exec -T bot python - <<'PY'
from db.database import DB
d = DB("/app/data/bot.db")
print("ishlar:", [tuple(r) for r in d.q("SELECT id,kind,state,substr(updated_at,12,8) FROM jobs ORDER BY id DESC LIMIT 4")])
print("testlar:", [tuple(r) for r in d.q("SELECT id,substr(title,1,40),status,(SELECT COUNT(*) FROM test_questions WHERE test_id=tests.id) FROM tests ORDER BY id DESC LIMIT 3")])
print("savollar:", [tuple(r) for r in d.q("SELECT status,COUNT(*) FROM questions GROUP BY status")])
for r in d.q("SELECT id,grade,subject,status FROM textbooks"):
    f = d.val("SELECT COUNT(*) FROM facts f JOIN topics t ON t.id=f.topic_id WHERE t.textbook_id=?", (r[0],), 0)
    dn = d.val("SELECT SUM(facts_done) FROM topics WHERE textbook_id=?", (r[0],), 0)
    print("darslik:", tuple(r), "fakt:", f, "tayyor mavzu:", dn)
print("sarf $:", round(d.val("SELECT SUM(cost_usd) FROM usage_log", (), 0) or 0, 3))
PY
sudo docker compose logs --since 15m bot 2>&1 | grep -vE "aiogram.event|httpx2" | tail -6 | cut -c1-200
