# Tarix test generatori — Telegram bot

Bot tarix darsligi (PDF) asosida **Milliy sertifikat shaklidagi** testlar tuzadi va Word + PDF fayllarini (javoblar kaliti alohida) beradi.

**Qat’iy qoidalar kodda bajariladi (faqat AI ga aytib qo‘yilmaydi):**

- Savollar **faqat shu darslik matnidan**. Har bir fakt darslikdagi so‘zma-so‘z iqtibos bilan tekshiriladi; iqtibosi topilmagan fakt bazaga kirmaydi. Savol va variantlardagi har bir atoqli ot va yil butun darslik matni bilan solishtiriladi — darslikda yo‘q nom yoki yil bo‘lsa, savol rad etiladi.
- Har bir savolni **alohida AI-tekshiruvchi javobsiz yechib ko‘radi**. Javobi kalit bilan mos kelmasa, ikki to‘g‘ri variant chiqsa yoki darslikda tasdiqlanmasa — savol testga tushmaydi.
- **Takrorlanmaslik**: aynan takror (hash), ma’no takrori (o‘xshashlik + AI-hakam), bitta fakt bitta testda bir marta, ishlatilgan fakt qayta ishlatilmaydi (faqat o‘qituvchi ruxsati bilan, boshqa turda). Bekor qilingan qoralama savollari ham, darslikning eski nashridagi savollar ham qayta chiqmaydi.
- Faktlar tugasa, bot savol sonini o‘zicha kamaytirmaydi — ochiq aytadi va nima qilishni so‘raydi.
- Botdan faqat `.env` dagi `ADMIN_IDS` foydalanadi. Boshqalarga: «Bu bot shaxsiy…» — AI chaqirilmaydi.

---

## 1. Kerak bo‘ladigan narsalar

1. **Bot tokeni** — Telegramda `@BotFather` → `/newbot` → nom bering → bergan tokenni saqlab qo‘ying.
2. **Claude API kaliti** — console.anthropic.com → *API Keys* → *Create Key*. Hisobda mablag‘ bo‘lishi kerak (*Billing*).
3. **Telegram ID** — bot ishga tushgach unga `/myid` yozing (yoki `@userinfobot`).
4. **Server** — pastdagi Oracle Cloud (bepul) yo‘riqnomasi.

> Kalitlarni hech kimga (jumladan chatga) yubormang. Ular faqat serverdagi `.env` fayliga yoziladi.

---

## 2. Oracle Cloud (bepul) serverga o‘rnatish

### 2.1. Virtual server yaratish
1. cloud.oracle.com → ro‘yxatdan o‘ting (karta faqat tekshirish uchun; *Always Free* resurslar pulsiz).
2. Menyu → **Compute → Instances → Create instance**.
3. **Image**: *Canonical Ubuntu 22.04* (yoki 24.04).
4. **Shape**: *Ampere → VM.Standard.A1.Flex*, 2 OCPU, 12 GB RAM (bepul chegara ichida). Agar «Out of capacity» desa — boshqa *Availability domain* ni tanlang yoki keyinroq urinib ko‘ring; oxirgi chora — *VM.Standard.E2.1.Micro* (1 GB RAM — o‘rnatish skripti swap qo‘shadi, lekin sekinroq ishlaydi).
5. **Add SSH keys** → *Generate a key pair for me* → **Save private key** (faylni yo‘qotmang!).
6. **Create**. 1–2 daqiqadan keyin *Public IP address* ko‘rinadi.

Bot faqat chiquvchi ulanish ishlatadi — hech qanday port ochish shart emas.

### 2.2. Serverga kirish
- **Windows 10/11**: *PowerShell* oching:
  ```
  ssh -i C:\Users\SIZ\Downloads\ssh-key-XXXX.key ubuntu@PUBLIC_IP
  ```
  («permissions too open» desa: fayl → *Properties → Security → Advanced* → meros (inheritance) ni o‘chirib, faqat o‘zingizni qoldiring.)
- Yoki Oracle sahifasidagi **Cloud Shell** / instansiya sahifasidagi *Console connection*.

### 2.3. Bitta buyruq bilan o‘rnatish
Serverda:
```
curl -fsSL https://raw.githubusercontent.com/crmprospect/tarix-test-bot/main/install.sh | bash
```
Skript Docker ni o‘rnatadi, kodni yuklaydi va **3 ta narsani so‘raydi**: bot tokeni, Claude kaliti, Telegram ID ingiz (kalit yozilayotganda ekranda ko‘rinmaydi — bu normal). Keyin botni ishga tushiradi. Birinchi marta 5–15 daqiqa.

Telegramda botga `/start` yozing. Tayyor.

### 2.4. Kundalik buyruqlar (serverda)
| Nima | Buyruq |
|---|---|
| Loglarni ko‘rish | `cd ~/tarix-test-bot && sudo docker compose logs -f --tail 50` |
| Qayta ishga tushirish | `cd ~/tarix-test-bot && sudo docker compose restart` |
| Yangilash | `cd ~/tarix-test-bot && ./update.sh` |
| Sozlamani o‘zgartirish | `nano ~/tarix-test-bot/.env` → `sudo docker compose up -d` |
| To‘xtatish | `cd ~/tarix-test-bot && sudo docker compose down` |

Server qayta yoqilsa, bot o‘zi ishga tushadi.

**Muhim:** baza, darsliklar va testlar `~/tarix-test-bot/data/` papkasida (doimiy disk). Bu papkani o‘chirmang — takrorlanmaslik shunga bog‘liq. Har kuni 03:00 da `data/backups/` ga nusxa olinadi (oxirgi 14 tasi), har yakshanba nusxa Telegramingizga keladi, `/eksport_baza` — istalgan payt.

### Boshqa variantlar
- **Istalgan VPS**: xuddi shu `install.sh`.
- **Railway**: GitHub repozitoriyani ulang, *Variables* ga `.env` dagi qiymatlarni kiriting, **Volume** qo‘shib `/app/data` ga ulang (aks holda har qayta ishga tushganda baza o‘chadi!).
- **O‘z kompyuteringizda (sinov)**: Python 3.12, `pip install -r requirements.txt`, `.env` yarating, `python -m bot.main`. PDF uchun LibreOffice, OCR uchun Tesseract (uzb) kerak.

---

## 3. Foydalanish

1. **Darslik yuklash** — `/yuklash` yoki PDF ni botga yuboring → sinf, fan, nashr yili.
   - **20 MB dan katta PDF**: Telegram botlarga katta fayl bermaydi. Faylni Google Drive ga yuklang → *Ulashish → Havolaga ega hamma* → **havolani botga yuboring**, bot o‘zi yuklab oladi. Yoki faylni serverdagi `~/tarix-test-bot/data/inbox/` ga qo‘yib, `/yuklash` → «Serverdagi fayllar».
2. Bot mavzular ro‘yxatini (raqam, nom, sahifalar) ko‘rsatadi. Tekshiring, kerak bo‘lsa **✏️ Tahrirlash**, so‘ng **✅ Tasdiqlash**. Tasdiqlanmaguncha bu darslikdan test tuzilmaydi.
3. Bot har bir mavzudan faktlarni ajratadi (bir marta; 8–9-sinf darsligi uchun ~10–30 daqiqa, taxminan $1–3). Yakunda hisobot: «25 mavzu, 2 100 fakt…».
4. **/andoza** → «Standart andozani tasdiqlash» (yoki rasmiy namunani yuklang — bot faqat tuzilishni oladi). Shundan keyin «Milliy sertifikat (45 ta)» rejimi ochiladi.
5. **/blok** — mavzular 4 tadan (1–4, 5–8, …; qoldiq 1 ta bo‘lsa oxirgi guruhga qo‘shiladi) — har biriga 45 talik test.
   **/test** — usta: sinf → fan → mavzular → soni → turlar → qiyinlik → narx ko‘rsatiladi → **Tuzish**.
   Erkin matn ham bo‘ladi: *«9-sinf jahon 1–4 mavzu, 30 ta, 5 tasi moslashtirish, o‘rta»*.
6. Test avval **qoralama** (PDF + kalit) bo‘lib keladi. **🔍 Birma-bir ko‘rib chiqish**: har savolda ✅ Qoldirish / 🔁 Almashtirish / ✏️ Tahrirlash. **✅ Hammasini tasdiqlash** → yakuniy Word, PDF va javoblar kaliti (izoh va darslik sahifasi bilan). 7 kunda tasdiqlanmagan qoralama bekor bo‘ladi.
7. **/variant** — 🔀 aralash nusxa (shu savollar, boshqa tartib — pulsiz) yoki 🆕 yangi variant (butunlay yangi savollar).

Boshqa buyruqlar: `/darsliklar`, `/mavzular`, `/tarix` (oldingi testlar fayllari), `/statistika` (har mavzuda nechta fakt qolgani), `/tekshirish` (yangi nashrdan keyin qayta ko‘rish kerak bo‘lgan savollar), `/xarajat`, `/sozlamalar` (limitlar, blok hajmi, qayta ishlatish ruxsati), `/eksport_baza`, `/yordam`.

**Darslikning yangi nashri** yuklansa: o‘zgarmagan mavzular faktlari va tarixi saqlanadi, o‘zgarganlari qayta ajratiladi, ularga tayangan savollar `/tekshirish` ga tushadi; takrorlanmaslik ikkala nashrga nisbatan ishlaydi.

---

## 4. Xarajat

- Faktlar bazasi (bir marta): darslik uchun ~$1–3.
- 45 talik test: taxminan $0.5–1.5 (tuzish + mustaqil tekshirish + qayta urinishlar). Tuzishdan oldin bot taxminiy narxni aytadi.
- Kunlik/oylik limit (`/sozlamalar`, standart $3 / $30) tugasa, tuzish to‘xtaydi.
- `.env` dagi `PRICE_*` — 1 mln token narxi. Joriy narxni Anthropic saytida tekshirib, kerak bo‘lsa o‘zgartiring (bot hisobi taxminiy; aniq hisob — console.anthropic.com).

---

## 5. Muammolar

| Belgi | Yechim |
|---|---|
| Bot javob bermayapti | `sudo docker compose logs --tail 50` — «.env faylida … yetishmayapti» bo‘lsa, `.env` ni to‘ldiring |
| «API kaliti noto‘g‘ri» | `.env` dagi `ANTHROPIC_API_KEY` ni tekshiring, `sudo docker compose up -d` |
| «API hisobida mablag‘ tugagan» | console.anthropic.com → Billing |
| «Bu bot shaxsiy» (sizga) | `.env` dagi `ADMIN_IDS` ga `/myid` dagi raqamni yozing |
| Mavzular noto‘g‘ri topildi | Tasdiqlashdan oldin ✏️ Tahrirlash (`5 sahifa: 34`, `5 nom: …`) |
| Skaner (rasm) PDF | Bot OCR qiladi (tesseract, o‘zbek lotin/kirill), sekinroq bo‘ladi |
| «N ta o‘rniga M ta savol» | Mavzuda ishlatilmagan fakt qolmagan. Ko‘proq mavzu tanlang yoki ♻️ ruxsat bering |

---

## 6. Dasturchi uchun

```
bot/        main.py (ishga tushirish), handlers/ (buyruqlar), middlewares/access.py (ADMIN_IDS), config.py
core/ingest/    pdf_reader (PyMuPDF + OCR), topics (mavzular), facts (iqtibos tekshiruvi), versioning, service
core/generate/  templates (andozalar JSON), prompts, schema (pydantic), engine (planner → generator → 5 qatlam), variants, edit
core/validate/  structure (1), fact_check (2), dedup (3), language (4), balance (5)
core/export/    docx_export (Word), service (LibreOffice → PDF, fayl tekshiruvi), venn.py
llm/        base.py (qayta urinish, xarajat logi, limit), providers.py (Anthropic, OpenAI, Mock)
db/         database.py (SQLite sxemasi)
tests/      pytest — AI soxta provayder bilan, pulsiz
```
Testlar: `pip install -r requirements-dev.txt && python -m pytest -q`

## 7. Telefondan o‘zgartirish (bulutli sessiya)

Claude ilovasi → **Code** → `crmprospect/tarix-test-bot` → o‘zgarishni so‘zlab bering. Tayyor bo‘lgach `main` ga yuboriladi (yoki PR ni GitHub da «Merge» qilasiz). Server har 3 daqiqada GitHub ni tekshiradi, botni o‘zi yangilaydi va Telegramga «✅ Bot yangilandi» deb yozadi (`deploy/autoupdate.sh`). Faqat hujjat yoki test o‘zgarsa, bot qayta ishga tushirilmaydi.
