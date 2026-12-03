"""Matn bilan ishlash: normallashtirish, hash, iqtibos qidirish, o‘xshashlik, kitobdan tashqari so‘zlarni topish."""
import bisect
import hashlib
import math
import re
from collections import Counter
from difflib import SequenceMatcher

SOFT = "\xad"
# o‘ / g‘ dagi belgi va tutuq belgisi uchun uchraydigan barcha variantlar
APOS_ALL = "‘’ʻʼ`´'′"
OKINA = "‘"   # o‘ g‘
TUTUQ = "’"   # ma’no
CYR = re.compile(r"[Ѐ-ӿ]")


# ------------------------------------------------------------------ normallashtirish
def fix_apostrophes(s: str) -> str:
    """o‘, g‘ (katta-kichik) dan keyin — ‘ (U+2018), qolgan joyda — ’ (U+2019)."""
    if not s:
        return s
    s = re.sub(f"([oOgG])[{APOS_ALL}]", lambda m: m.group(1) + OKINA, s)
    s = re.sub(f"(?<=[A-Za-z])[{APOS_ALL.replace(OKINA, '')}](?=[a-zA-Z])", TUTUQ, s)
    return s


def norm(s: str) -> str:
    """Solishtirish uchun: kichik harf, bir xil apostrof, tinish belgilarisiz, bitta bo‘shliq."""
    s = (s or "").replace(SOFT, "")
    s = re.sub(r"-\s*\n\s*", "", s)                       # satr oxiridagi bo‘g‘in ko‘chirish
    for ch in APOS_ALL:
        s = s.replace(ch, "'")
    s = s.lower()
    s = re.sub(r"[^\w\s']", " ", s)
    s = s.replace("_", " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def norm_hash(stem: str, options: dict | list | None = None) -> str:
    """Savol matni + variantlar (alifbo tartibida) -> SHA-256."""
    parts = [norm(stem)]
    if options:
        vals = options.values() if isinstance(options, dict) else options
        parts += sorted(norm(str(v)) for v in vals)
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def has_cyrillic(s: str) -> bool:
    return bool(CYR.search(s or ""))


def cyrillic_ratio(s: str) -> float:
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if CYR.match(c)) / len(letters)


# ------------------------------------------------------------------ iqtibos
def _squash(s: str) -> str:
    return norm(s).replace(" ", "")


def quote_in_text(quote: str, text: str, fuzzy: float = 0.9) -> bool:
    """Iqtibos matnda so‘zma-so‘z (normallashtirilgan holda) bormi.
    «…» bilan qisqartirilgan bo‘lsa, har bir bo‘lak alohida qidiriladi.
    Bo‘shliqlar hisobga olinmaydi (PDF da so‘zlar yopishib yoki bo‘linib qoladi)."""
    if not quote or len(norm(quote)) < 8:
        return False
    hay = _squash(text)
    parts = [p for p in re.split(r"…|\.\.\.|\[\.\.\.\]", quote)]
    parts = [p for p in parts if len(norm(p).split()) >= 2] or [quote]
    for part in parts:
        n = _squash(part)
        if not n:
            continue
        if n in hay:
            continue
        if fuzzy >= 1.0 or len(n) < 20:
            return False
        L = len(n)
        # anchor: birinchi 12 belgi atrofida izlash (tez)
        best = 0.0
        anchors = {n[:12], n[L // 2: L // 2 + 12], n[-12:]}
        starts = set()
        for a in anchors:
            off = {n[:12]: 0, n[L // 2: L // 2 + 12]: L // 2, n[-12:]: L - 12}[a]
            i = hay.find(a)
            while i != -1 and len(starts) < 40:
                starts.add(max(0, i - off))
                i = hay.find(a, i + 1)
        for st in starts:
            best = max(best, SequenceMatcher(None, n, hay[st:st + L + 10], autojunk=False).ratio())
            if best >= fuzzy:
                break
        if best < fuzzy:
            return False
    return True


# ------------------------------------------------------------------ o‘xshashlik
def _ngrams(s: str, n: int = 3) -> Counter:
    s = f" {norm(s)} "
    return Counter(s[i:i + n] for i in range(max(0, len(s) - n + 1)))


def ngram_vector(s: str) -> Counter:
    return _ngrams(s, 3)


def cosine(a: Counter | list, b: Counter | list) -> float:
    if isinstance(a, list):
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return dot / (na * nb) if na and nb else 0.0
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def text_similarity(a: str, b: str) -> float:
    return cosine(ngram_vector(a), ngram_vector(b))


# ------------------------------------------------------------------ kitobdan tashqari ma’lumot
WORD = re.compile(r"[A-Za-zÀ-ÿЀ-ӿ'‘’ʻʼ]+")
NUM = re.compile(r"\d{3,4}")
# gap boshidagi yoki umumiy so‘zlar — nom deb hisoblanmaydi
COMMON_CAP = set("""a b c d e f i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx xxi
javob javobi savol savollar mavzu mavzuda darslik darslikda ikkalasiga ikkalasi faqat birinchisiga ikkinchisiga
qaysi qachon kim kimlar kimga kimning nima nimalar nimaga necha nechanchi nechta qanday qayerda qayerga qancha nega
nima_uchun tavsif tavsifi tavsifda voqealarni voqea voqealar voqeani voqeaning to'g'ri noto'g'ri fikrlarni fikrlar fikr
jadvalda jadval jadvalni diagrammaning diagramma diagrammada eng mos moslashtiring moslikni berilgan quyidagi ushbu
bu shu ular u o'sha xronologik ketma-ketlikda ketma ketlikda joylashtiring aniqlang toping ko'rsating belgilang
sabab sababi sabablari natija natijasi natijalari oqibati oqibatlari tarixiy shaxs shaxsni davlat davlatni hukmdor
yil yilda yili asr asrda birinchi ikkinchi uchinchi chap o'ng kirish parcha parchada manba manbada hujjat hujjatda
mazkur keltirilgan ma'lumot ma'lumotlar ma'lumotni band bandlar raqamlangan variant variantlar mavzular hammasi
avval keyin oldin so'ng dastlab ilk oxirgi soha qism qismlariga qismiga to'plam ro'yxat ro'yxatdan tanlang yozing
eslang izoh izohi tasdiq tasdiqlovchi muhim asosiy umumiy chapdagi o'ngdagi ustun ustundagi jadvaldagi
quyidagilardan berilganlardan berilgan quyida tavsiflangan moslang moslashtiring xronologik tartibda tartibini
ketma ketligini fikr fikrlardan to'g'risi noto'g'risi ikkinchisi birinchisi""".split())


class BookVocab:
    """Darslikdagi barcha so‘zlar va raqamlar. Savol/variantdagi atoqli otlar va yillar shu yerda
    bo‘lishi shart (o‘zbekcha qo‘shimchalar hisobga olinadi: «Napoleonning» -> «Napoleon»)."""

    def __init__(self, text: str):
        t = norm(text)
        self.words = sorted(set(t.split()))
        self.numbers = set(NUM.findall(text))

    def has_word(self, w: str) -> bool:
        w = norm(w).replace(" ", "")
        if not w:
            return True
        i = bisect.bisect_left(self.words, w)
        if i < len(self.words) and self.words[i] == w:
            return True
        # qo‘shimchalarni olib tashlab ko‘rish: o‘zak kamida 4 harf
        for cut in range(1, min(8, len(w) - 3)):
            root = w[:-cut]
            j = bisect.bisect_left(self.words, root)
            if j < len(self.words) and self.words[j].startswith(root):
                return True
        return False

    def foreign_terms(self, text: str) -> list[str]:
        """Matndagi darslikda uchramaydigan atoqli otlar (bosh harfli so‘zlar) va 3–4 xonali raqamlar."""
        bad = []
        for n in NUM.findall(text or ""):
            if n not in self.numbers:
                bad.append(n)
        sentences = re.split(r"(?<=[.!?:;])\s+|\n|^\s*\d+\)\s*|\b[a-fA-F]\)\s*", text or "")
        for sent in sentences:
            toks = WORD.findall(sent)
            for k, tok in enumerate(toks):
                if not tok[0].isupper() or len(tok) < 3:
                    continue
                if k == 0:      # gap boshidagi so‘z — oddiy so‘z bo‘lishi mumkin
                    if self.has_word(tok):
                        continue
                if norm(tok) in COMMON_CAP or norm(tok).replace("’", "'") in COMMON_CAP:
                    continue
                if tok.isupper() and len(tok) <= 6 and all(c in "IVXLCM" for c in tok):
                    continue
                if not self.has_word(tok):
                    bad.append(tok)
        return list(dict.fromkeys(bad))


# ------------------------------------------------------------------ kirill -> lotin (o‘zbek)
_C2L = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i",
        "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
        "у": "u", "ф": "f", "х": "x", "ц": "s", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "’", "ы": "i", "ь": "",
        "э": "e", "ю": "yu", "я": "ya", "ў": "o‘", "қ": "q", "ғ": "g‘", "ҳ": "h"}


def to_latin(s: str) -> str:
    out = []
    for i, ch in enumerate(s):
        low = ch.lower()
        if low in _C2L:
            r = _C2L[low]
            if low == "е" and (i == 0 or not s[i - 1].isalpha()):
                r = "ye"
            if ch.isupper() and r:
                r = r[0].upper() + r[1:]
            out.append(r)
        else:
            out.append(ch)
    return "".join(out)
