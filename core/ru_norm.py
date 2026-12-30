"""Подготовка текста к озвучке: числа, время, даты, проценты, градусы — словами.

Русская модель Shtorm (PocketTTS-RU) цифр не читает — их нужно перевести
в слова до синтеза. Примеры:
    «-18°C»        -> «минус восемнадцать градусов»
    «14:05»        -> «четырнадцать ноль пять»
    «17 декабря»   -> «семнадцатое декабря»
    «в 2026 году»  -> «в две тысячи двадцать шестом году»
    «78%»          -> «семьдесят восемь процентов»
    «3 м/с»        -> «три метра в секунду»
"""
import re

_STRESS_DB = __import__("os").environ.get(
    "RU_STRESS_DB",
    __import__("os").path.expanduser("~/anatoliy/ru_stress.db"),
)
_stress_conn = None
_stress_cache = {}


def _stress_db():
    global _stress_conn
    if _stress_conn is None and __import__("os").path.exists(_STRESS_DB):
        import sqlite3

        _stress_conn = sqlite3.connect(_STRESS_DB, check_same_thread=False)
    return _stress_conn


def _accent_word(word):
    """Шаблон с '+' из словаря RUAccent -> слово с U+0301 после ударной гласной."""
    low = word.lower()
    if "ё" in low or sum(1 for ch in low if ch in "аеиоуыэюя") <= 1:
        return word  # «ё» и односложные слова в ударении не нуждаются
    if low in _stress_cache:
        tmpl = _stress_cache[low]
    else:
        conn = _stress_db()
        tmpl = None
        if conn is not None:
            try:
                row = conn.execute("SELECT marked FROM accents WHERE word=?", (low,)).fetchone()
                tmpl = row[0] if row else None
            except Exception:
                tmpl = None
        if len(_stress_cache) > 30000:
            _stress_cache.clear()
        _stress_cache[low] = tmpl
    if not tmpl:
        return word
    out, i, stressed = [], 0, False
    for ch in tmpl:
        if ch == "+":
            stressed = True
            continue
        if i < len(word):
            out.append(word[i])
            i += 1
            if stressed and word[i - 1].lower() in "аеёиоуыэюя":
                out.append("\u0301")
                stressed = False
    if i < len(word):
        out.append(word[i:])
    return "".join(out)


_STRESS_WORD = re.compile(r"[А-Яа-яЁё]+")


def add_stress(text):
    """Расставить ударения (U+0301) по словарю RUAccent; слова вне словаря — как есть."""
    def repl(match):
        token = match.group(0)
        if token.isupper():  # аббревиатуры не трогаем
            return token
        return _accent_word(token)

    return _STRESS_WORD.sub(repl, text)


_ONES_M = ["ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_ONES_F = ["ноль", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_TEENS = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
          "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят",
         "восемьдесят", "девяносто"]
_HUNDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот",
          "восемьсот", "девятьсот"]
_ORD_M = {
    0: "нулевой", 1: "первый", 2: "второй", 3: "третий", 4: "четвёртый", 5: "пятый", 6: "шестой",
    7: "седьмой", 8: "восьмой", 9: "девятый", 10: "десятый", 11: "одиннадцатый", 12: "двенадцатый",
    13: "тринадцатый", 14: "четырнадцатый", 15: "пятнадцатый", 16: "шестнадцатый",
    17: "семнадцатый", 18: "восемнадцатый", 19: "девятнадцатый", 20: "двадцатый", 30: "тридцатый",
    40: "сороковой", 50: "пятидесятый", 60: "шестидесятый", 70: "семидесятый", 80: "восьмидесятый",
    90: "девяностый", 100: "сотый", 200: "двухсотый", 300: "трёхсотый", 400: "четырёхсотый",
    500: "пятисотый", 600: "шестисотый", 700: "семисотый", 800: "восьмисотый", 900: "девятисотый",
}
_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
           "октября", "ноября", "декабря")


def plural(n, one, few, many):
    n = abs(int(n)) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def _triad(n, feminine=False):
    ones = _ONES_F if feminine else _ONES_M
    out = []
    h, rest = divmod(n, 100)
    if h:
        out.append(_HUNDS[h])
    if rest >= 20:
        t, o = divmod(rest, 10)
        out.append(_TENS[t])
        if o:
            out.append(ones[o])
    elif rest >= 10:
        out.append(_TEENS[rest - 10])
    elif rest > 0:
        out.append(ones[rest])
    return out


def cardinal(n, feminine=False):
    n = int(n)
    if n < 0:
        return "минус " + cardinal(-n, feminine)
    if n == 0:
        return "ноль"
    parts = []
    mln, rest = divmod(n, 1000000)
    if mln:
        parts += cardinal(mln).split() + [plural(mln, "миллион", "миллиона", "миллионов")]
    ths, rest = divmod(rest, 1000)
    if ths:
        parts += _triad(ths, True) + [plural(ths, "тысяча", "тысячи", "тысяч")]
    if rest:
        parts += _triad(rest, feminine)
    return " ".join(p for p in parts if p).strip()


def _inflect_ordinal(word, form):
    """Мужской именительный -> нужная форма: fem, nom_n, gen, prep."""
    if form in ("nom_m", None):
        return word
    if form == "fem":
        if word.endswith("ий"):
            return word[:-2] + "ья"
        if word.endswith("ой"):
            return word[:-2] + "ая"
        if word.endswith("ый"):
            return word[:-2] + "ая"
        return word
    if form == "fem_obl":
        if word.endswith("ий"):
            return word[:-2] + "ьей"
        if word.endswith("ой"):
            return word[:-2] + "ой"
        if word.endswith("ый"):
            return word[:-2] + "ой"
        return word
    if form == "nom_n":
        if word.endswith("ий"):
            return word[:-2] + "ье" if word.endswith("тий") else word[:-2] + "ее"
        if word.endswith("ой"):
            return word[:-2] + "ое"
        if word.endswith("ый"):
            return word[:-2] + "ое"
        return word
    if form == "gen":
        if word.endswith("ий"):
            return word[:-2] + ("ьего" if word.endswith("тий") else "его")
        if word.endswith("ой"):
            return word[:-2] + "ого"
        if word.endswith("ый"):
            return word[:-2] + "ого"
        return word
    if form == "prep":
        if word.endswith("ий"):
            return word[:-2] + ("ьем" if word.endswith("тий") else "ем")
        if word.endswith("ой"):
            return word[:-2] + "ом"
        if word.endswith("ый"):
            return word[:-2] + "ом"
        return word
    return word


def ordinal(n, form="nom_m"):
    n = int(n)
    if n < 0:
        return "минус " + ordinal(-n, form)
    if n == 0:
        return _inflect_ordinal(_ORD_M[0], form)
    parts = []
    if n >= 1000:
        ths, rest = divmod(n, 1000)
        if rest == 0:
            return cardinal(n)  # «две тысячи» — порядковое редкое
        # «в 1781 году» -> «в тысяча семьсот восемьдесят первом году» (без «одна»)
        parts.append("тысяча" if ths == 1 else cardinal(ths * 1000))
        n = rest
    h, rest = divmod(n, 100)
    if h:
        if rest == 0:
            return " ".join(parts + [_inflect_ordinal(_ORD_M[h * 100], form)])
        parts.append(_HUNDS[h])
        n = rest
    if n >= 20:
        t, o = divmod(n, 10)
        if o == 0:
            parts.append(_inflect_ordinal(_ORD_M[t * 10], form))
            return " ".join(parts)
        parts.append(_TENS[t])
        parts.append(_inflect_ordinal(_ORD_M[o], form))
        return " ".join(parts)
    parts.append(_inflect_ordinal(_ORD_M[n], form))
    return " ".join(parts)


_MINUS = r"(?:-|−|–)"
_NUM = r"\d+(?:\s\d{3})*"

# Латиница: модель её не читает — переводим в кириллицу (частые термины + буквы).
_LATIN_WORDS = {
    "wi-fi": "вай фай", "wifi": "вай фай", "wi fi": "вай фай", "bluetooth": "блютуз",
    "chatgpt": "чат джи пи ти", "gpt": "джи пи ти", "openai": "опен эй ай", "ai": "эй ай",
    "iphone": "айфон", "ipad": "айпад", "macbook": "макбук", "youtube": "ютуб", "google": "гугл",
    "internet": "интернет", "online": "онлайн", "offline": "офлайн", "vpn": "вэ пэ эн",
    "usb": "ю эс би", "sms": "эс эм эс", "pdf": "пэ дэ эф", "tv": "ти ви", "it": "айти",
    "ok": "окей", "okay": "окей", "app": "эпп", "site": "сайт", "e-mail": "имейл", "email": "имейл",
    "id": "ай ди", "pro": "про", "max": "макс", "mini": "мини", "plus": "плюс",
    "cd": "си ди", "dvd": "ди ви ди",
    # термин «Дизайна Человека» и частые слова из книг
    "human": "хьюман", "design": "дизайн", "system": "систем", "telegram": "телеграм",
    "channel": "канал", "istratius": "истратиус", "center": "центр", "centers": "центры",
    "type": "тип", "profile": "профиль", "authority": "авторитет", "strategy": "стратегия",
    "generator": "генератор", "projector": "проектор", "manifestor": "манифестор",
    "reflector": "рефлектор",
}

# --- римские цифры: «ЧАСТЬ II» -> «ЧАСТЬ вторая», «в XXI веке» -> «в двадцать первом веке» ---
_ROMAN_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё0-9])([IVXLCDM]{1,7})(?![A-Za-zА-Яа-яЁё0-9])")
_ROMAN_FEM_BEFORE = {
    "часть", "глава", "книга", "ступень", "категория", "группа", "серия", "сцена",
    "степень", "стадия", "часть",
}
_ROMAN_MASC_BEFORE = {"том", "раздел", "вариант", "тип", "этап", "уровень", "класс"}
_ROMAN_NEXT_ORDINAL = ("век", "столет", "тысячелет", "съезд", "конгресс", "олимпиад")


def _roman_to_int(s):
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = 0
    prev = 0
    for ch in reversed(s):
        v = vals[ch]
        total += -v if v < prev else v
        prev = max(prev, v)
    return total


def _int_to_roman(n):
    table = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
             (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
    out = []
    for v, s in table:
        while n >= v:
            out.append(s)
            n -= v
    return "".join(out)


def _roman_word(text):
    """Заменяет римские числительные словами там, где это явно число."""
    def repl(m):
        token = m.group(1)
        val = _roman_to_int(token)
        if val <= 0 or val > 2000 or _int_to_roman(val) != token:
            return token
        before = text[:m.start()].rstrip().split()
        after = text[m.end():].lstrip().split()
        prev = before[-1].lower().strip(".,;:()«»\"'—–-") if before else ""
        nxt = after[0].lower() if after else ""
        if prev in _ROMAN_FEM_BEFORE:
            return ordinal(val, "fem")
        if prev in _ROMAN_MASC_BEFORE:
            return ordinal(val, "nom_m")
        if nxt.startswith(_ROMAN_NEXT_ORDINAL):
            return ordinal(val, "prep" if prev in ("в", "на") else "nom_m")
        if prev == "" and m.end() < len(text) and text[m.end()] in ".)":
            return ordinal(val, "nom_m")
        return token
    return _ROMAN_RE.sub(repl, text)


# единицы измерения: «5 кг» -> «пять килограммов»
_UNITS = (
    ("мл", "миллилитр", "миллилитра", "миллилитров"),
    ("кг", "килограмм", "килограмма", "килограммов"),
    ("км", "километр", "километра", "километров"),
    ("см", "сантиметр", "сантиметра", "сантиметров"),
    ("мм", "миллиметр", "миллиметра", "миллиметров"),
    ("мин", "минута", "минуты", "минут"),
    ("шт", "штука", "штуки", "штук"),
    ("л", "литр", "литра", "литров"),
    ("ч", "час", "часа", "часов"),
    ("м", "метр", "метра", "метров"),
    ("г", "грамм", "грамма", "граммов"),
)
_ORD_SUFFIX_FORMS = {
    "й": "nom_m", "ый": "nom_m", "ий": "nom_m", "ой": "nom_m",
    "я": "fem", "ая": "fem", "е": "nom_n", "ое": "nom_n",
    "го": "gen", "ого": "gen", "м": "prep", "ом": "prep",
}
_DIGRAPHS = (
    ("shch", "щ"), ("sch", "щ"), ("tch", "ч"), ("ch", "ч"), ("sh", "ш"), ("zh", "ж"),
    ("kh", "х"), ("th", "т"), ("ph", "ф"), ("ck", "к"), ("qu", "кв"), ("ts", "ц"),
    ("ya", "я"), ("yu", "ю"), ("yo", "ё"), ("ye", "е"), ("oo", "у"), ("ee", "и"),
    ("ou", "ау"), ("ow", "оу"), ("ai", "эй"), ("ay", "эй"),
)
_LETTERS = {
    "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х", "i": "и",
    "j": "дж", "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р",
    "s": "с", "t": "т", "u": "у", "v": "в", "w": "в", "x": "кс", "y": "и", "z": "з",
}


def _latin_word(word):
    low = word.lower()
    if low in _LATIN_WORDS:
        return _LATIN_WORDS[low]
    if len(low) == 1:
        if low == "g":
            return "джи"  # «G-центр» в Дизайне Человека
        return _LETTERS.get(low, low)
    out = []
    i = 0
    while i < len(low):
        for src, dst in _DIGRAPHS:
            if low.startswith(src, i):
                out.append(dst)
                i += len(src)
                break
        else:
            ch = low[i]
            if ch == "c" and i + 1 < len(low) and low[i + 1] in "eiy":
                out.append("с")
            elif ch.isalpha() and ch.isascii():
                out.append(_LETTERS.get(ch, ""))
            i += 1
    return "".join(out)


def _latin(text):
    # дефис внутри латинского слова (Wi-Fi, e-mail), но не «G-центр»
    def repl(m):
        word = _latin_word(m.group(0))
        # «Telegram-канал» / «G-центр»: дефис с кириллицей оставляем приклеенным
        tail = "" if (m.end() < len(text) and text[m.end()] == "-") else " "
        return " " + word + tail
    return re.sub(r"[A-Za-z][A-Za-z0-9'’]*(?:-[A-Za-z0-9'’]+)*", repl, text)


def _plain_number(match, feminine=False):
    raw = match.group(0).replace(" ", "")
    return cardinal(int(raw), feminine)



_URL_RE = re.compile(r"https?://[^\s)>\]]+|www\.[^\s)>\]]+", re.I)
_DOMAIN_RE = re.compile(r"\b[a-zа-я0-9][a-zа-я0-9-]*\.(?:ru|com|org|net|info|io|tv|fm|by|kz|ua|su|рф|me|co|app|dev|gov|edu)(?:/\S*)?\b", re.I)
_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_REF = re.compile(r"\[\s*\d+\s*\]|\[\s*(?:источник|source|ссылка|фото|файл|изображение)[^\]]*\]", re.I)
_SRC_PAREN = re.compile(r"\(\s*(?:источник|source|фото|файл|ссылка|изображение|скриншот|по данным)[^)]*\)", re.I)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u2190-\u21FF\u2B00-\u2BFF\u2022\u00B7\u25CF\u25AA-\u25FE]+")

_SUBS = [
    (re.compile(r"т\.\s*д\."), "так далее"),
    (re.compile(r"т\.\s*п\."), "тому подобное"),
    (re.compile(r"т\.\s*е\."), "то есть"),
    (re.compile(r"т\.\s*к\."), "так как"),
    (re.compile(r"\betc\.?(?=\s|$)"), "и так далее"),
    (re.compile(r"\be\.\s?g\."), "например"),
    (re.compile(r"\bi\.\s?e\."), "то есть"),
    (re.compile(r"\bvs\.?(?=\s)"), "против"),
    (re.compile(r"\bнапр\."), "например"),
    (re.compile(r"\bСША\b"), "Соединённые Штаты"),
    (re.compile(r"\bРФ\b"), "Россия"),
    (re.compile(r"\bСССР\b"), "Советский Союз"),
    (re.compile(r"№\s*"), "номер "),
    (re.compile(r"(\d+)\s*г\.(?=\s|$|,|\))"), r"\1 года"),
    (re.compile(r"\bгг\."), "годы"),
    (re.compile(r"\bтыс\."), "тысяч"),
    (re.compile(r"\bмлн\.?"), "миллионов"),
    (re.compile(r"\bмлрд\.?"), "миллиардов"),
    (re.compile(r"\bруб\."), "рублей"),
    (re.compile(r"\bкоп\."), "копеек"),
    (re.compile(r"\bстр\."), "страниц"),
    (re.compile(r"\bрис\."), "рисунок"),
    (re.compile(r"\bтабл\."), "таблица"),
    (re.compile(r"\bсм\."), "смотри"),
    (re.compile(r"\bдр\."), "другие"),
]


def speakable(text):
    """Убрать из ответа то, что не нужно читать вслух: ссылки, домены, сноски, markdown,
    эмодзи, сокращения с точками. Для голосового сервера (Shtorm/Fish)."""
    t = text or ""
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = _MD_LINK.sub(r"\1", t)
    t = _URL_RE.sub(" ", t)
    t = _DOMAIN_RE.sub(" ", t)
    t = _REF.sub(" ", t)
    t = _SRC_PAREN.sub(" ", t)
    t = re.sub(r"\(\s*(?:источник|source)\s*:?\s*$", " ", t, flags=re.I)
    t = _EMOJI.sub(" ", t)
    t = re.sub(r"(?m)^\s*#{1,6}\s*", "", t)
    t = re.sub(r"(?m)^\s*[-*•]\s+", "", t)
    t = re.sub(r"[*_`#>|]+", " ", t)
    t = t.replace("©", " ").replace("®", " ").replace("™", " ")
    for pattern, replacement in _SUBS:
        t = pattern.sub(replacement, t)
    t = re.sub(r"\(\s*\)", " ", t)  # пустые скобки после удаления ссылок
    t = re.sub(r"\s+", " ", t).strip()
    return t


def normalize(text):
    """Цифры, латиница и символы русского текста -> слова. Идемпотентно."""
    t = _roman_word(text)
    t = _latin(t)
    # диапазон чисел «2024–2026» — это не минус
    t = re.sub(r"(?<=\d)\s*[-–—]\s*(?=\d)", " — ", t)
    # температура: -18°C, +5 °, 3 градуса, -18,5°
    def _num_words(raw):
        if "," in raw or "." in raw:
            whole, frac = re.split(r"[,.]", raw, maxsplit=1)
            return cardinal(int(whole)) + " запятая " + " ".join(cardinal(int(d)) for d in frac)
        return cardinal(int(raw))

    def _temp(m):
        sign = m.group("sign")
        raw = m.group("num")
        value = int(re.split(r"[,.]", raw)[0])
        word = _num_words(raw)
        if sign:
            word = ("плюс " if sign == "+" else "минус ") + word
        return word + " " + plural(value, "градус", "градуса", "градусов") + " "

    t = re.sub(r"(?P<sign>[+\-−–])?(?P<num>\d+(?:[,.]\d+)?)\s*°\s*(?:[CFСKкFф]|Цельсия)?", _temp, t)
    # время ЧЧ:ММ
    def _time(m):
        h, mi = int(m.group(1)), int(m.group(2))
        if mi == 0:
            return cardinal(h) + " " + plural(h, "час", "часа", "часов")
        if mi < 10:
            return cardinal(h) + " ноль " + cardinal(mi)
        return cardinal(h) + " " + cardinal(mi)

    t = re.sub(r"\b(\d{1,2})[:.](\d{2})\b", _time, t)
    # дата: 17 декабря -> семнадцатое декабря
    def _date(m):
        return ordinal(int(m.group(1)), "nom_n") + " " + m.group(2)

    t = re.sub(r"\b(\d{1,2})\s+(%s)\b" % "|".join(_MONTHS), _date, t)
    # год: в 2026 году / 2026 год / 2026 года
    def _year(m):
        year = int(m.group(1))
        word = m.group(2).lower()
        if word.startswith("году"):
            return ordinal(year, "prep") + " году"
        if word.startswith("года"):
            return ordinal(year, "gen") + " года"
        return ordinal(year, "nom_m") + " год"

    t = re.sub(r"\b(1[0-9]{3}|20[0-9]{2})\s*(году|год|года)\b", _year, t)
    # проценты
    t = re.sub(r"(\d+)\s*%", lambda m: cardinal(int(m.group(1))) + " " + plural(int(m.group(1)), "процент", "процента", "процентов"), t)
    # рубли
    t = re.sub(r"(\d[\d\s]*?)\s*(?:₽|руб\.?(?=\s|$))", lambda m: cardinal(int(m.group(1).replace(" ", ""))) + " " + plural(int(m.group(1).replace(" ", "")), "рубль", "рубля", "рублей"), t)
    # «4-й линии», «2-й главе» -> женский косвенный падеж: четвёртой линии, второй главе
    t = re.sub(r"(?<![\w])(\d+)-(ый|ий|ой|й)\b(?=\s+(?:лини|глав|част|страниц|книг|ступен|категор|групп|сери|сцен|степен|стади|двер|комнат|секунд|минут|недел))",
               lambda m: ordinal(int(m.group(1)), "fem_obl"), t)
    # порядковые с дефисом: 1-й, 2-я, 5-го, в 3-м
    t = re.sub(r"(?<![\w])(\d+)-(ый|ий|ой|ая|ое|ого|ом|й|я|е|го|м)\b",
               lambda m: ordinal(int(m.group(1)), _ORD_SUFFIX_FORMS[m.group(2)]), t)
    # единицы измерения: 5 кг, 10 км, 3 см, 2 л, 15 мин, 2 ч, 100 г
    def _unit_repl(one, few, many):
        def repl(m):
            raw = m.group(1).replace(" ", "")
            word = _num_words(raw)
            whole = int(float(raw.replace(",", ".")))
            return word + " " + plural(whole, one, few, many)
        return repl

    for abbr, one, few, many in _UNITS:
        t = re.sub(r"(?<![\w])(\d+(?:[,.]\d+)?)\s*" + abbr + r"\b(?!\s*/)", _unit_repl(one, few, many), t)
    # градусов без знака уже обработано выше; дробные числа: 1,5 -> один запятая пять
    t = re.sub(r"(\d+)[,.](\d+)", lambda m: cardinal(int(m.group(1))) + " запятая " + " ".join(cardinal(int(d)) for d in m.group(2)), t)
    # единицы
    t = re.sub(r"(\d[\d\s]*?)\s*м/с\b", lambda m: cardinal(int(m.group(1).replace(" ", ""))) + " " + plural(int(m.group(1).replace(" ", "")), "метр", "метра", "метров") + " в секунду", t)
    t = re.sub(r"(\d[\d\s]*?)\s*км/ч\b", lambda m: cardinal(int(m.group(1).replace(" ", ""))) + " " + plural(int(m.group(1).replace(" ", "")), "километр", "километра", "километров") + " в час", t)
    # оставшиеся целые числа (включая минус и разряды через пробел)
    def _left(m):
        sign = m.group("sign")
        raw = m.group("num").replace(" ", "")
        return ("минус " if sign in ("-", "−", "–") else "плюс " if sign == "+" else "") + cardinal(int(raw))

    t = re.sub(r"(?P<sign>[+\-−–])?(?<![\w])(?P<num>\d+(?:\s\d{3})*)(?![\w])", _left, t)
    # «плюс» без числа не оставляем: «+» в тексте -> плюс
    t = re.sub(r"(?<![\w])\+(?=\s|$)", "плюс ", t)
    t = re.sub(r"\s+([,.!?;:…)\]])", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t
