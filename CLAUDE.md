# Tarix test generatori — Telegram bot

Foydalanuvchi: Asror Boliyev (Prospect o‘quv markazi), dasturchi emas — u bilan **o‘zbek tilida (lotin)**, oddiy so‘zlar bilan gaplashing.
Bot darslik PDF laridan Milliy sertifikat shaklidagi (45 talik) tarix testlarini tuzadi. To‘liq texnik vazifa va arxitektura — `README.md` (6-bo‘lim).

## Qat’iy qoidalar (kodda bajariladi, buzmang)
- Savollar faqat darslik matnidan: faktlar iqtibos bilan tekshiriladi (`core/ingest/facts.py`), savol/variantlardagi nom va yillar darslik lug‘ati bilan solishtiriladi (`core/validate/language.py`).
- Har savolni alohida AI-tekshiruvchi javobsiz yechadi (`core/validate/fact_check.py`).
- Takrorlanmaslik (`core/validate/dedup.py`): norm_hash, o‘xshashlik, fakt bir marta.
- Faqat `ADMIN_IDS` foydalanadi (`bot/middlewares/access.py`), boshqalarga AI chaqirilmaydi.
- Kalitlar faqat serverdagi `.env` da. Hech qachon kodga, chatga, gitga yozilmaydi.

## Ishlash tartibi
- Testlar: `pip install -r requirements-dev.txt && python -m pytest -q` (AI soxta provayder bilan, pulsiz). O‘zgarishdan keyin testlar o‘tishi shart.
- Foydalanuvchiga ko‘rinadigan matnlar — o‘zbekcha; `o‘ g‘` uchun ‘ (U+2018), tutuq ’ (U+2019).
- **Deploy avtomatik**: `main` tarmog‘iga push qilingan o‘zgarishni server 3 daqiqa ichida o‘zi oladi, Docker ni qayta yig‘adi va adminga Telegramda «✅ Bot yangilandi» yoki «❌ …» deb yozadi (`deploy/autoupdate.sh`). Shuning uchun:
  - o‘zgarish tayyor va testlar o‘tgach, foydalanuvchi rozi bo‘lsa — `main` ga push qiling (yoki PR ochib, foydalanuvchiga «Merge» ni bosishni ayting);
  - `main` ga sinalmagan kod yubormang — u darhol ishlayotgan botga tushadi;
  - qayta ishga tushganda yarim qolgan ishlar to‘xtaydi, bot «Davom ettiraymi?» deb so‘raydi.
- Server: Oracle Cloud (Oracle Linux 9, Docker), papka `~/tarix-test-bot`, ma’lumotlar `data/` (baza, darsliklar) — **o‘chirilmaydi**. Bulutli sessiyadan serverga SSH yo‘q; holatni foydalanuvchi Telegramda ko‘radi (`/xarajat`, `/statistika`, `/darsliklar`).
- Sozlamalar `.env` da (`.env.example` ga qarang). Yangi sozlama qo‘shsangiz, standart qiymati bilan ishlaydigan qiling — serverdagi `.env` ni bulutdan o‘zgartirib bo‘lmaydi.
