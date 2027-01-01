"""Нормализация значений для СРАВНЕНИЯ. Дословное значение источника хранится отдельно (fact.value_raw) и никогда
не заменяется нормализованным. Нормализация может «склеить» визуально похожие символы (кириллица/латиница, «З»/«3»),
поэтому различия дословных написаний при равенстве нормализованных значений сообщаются отдельно (raw_spelling_diffs)."""
import re, unicodedata
from decimal import Decimal
from .util import parse_date, to_decimal, fmt_dec

VALUE_TYPES = ("code", "standard", "date", "number", "quantity", "enum", "text")

# Кириллические буквы, по начертанию совпадающие с латинскими или цифрами (после перевода в верхний регистр).
_FOLD = {"А": "A", "В": "B", "Е": "E", "Ё": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
         "Т": "T", "Х": "X", "У": "Y", "З": "3", "І": "I", "Ѕ": "S", "Ј": "J"}
_SEP = re.compile(r"[\s\-‐‑‒–—−.№_]+")


def _fold_char(ch):
    c = ch.upper()
    c = _FOLD.get(c, c)
    if c == "O":
        c = "0"
    return c


def strip_separators(s):
    return _SEP.sub("", "" if s is None else str(s))


def norm_code(s):
    """Номер документа, марка, код: регистр, разделители (пробел, дефис, тире, точка, №, _) и похожие символы
    не различаются. «ЛСЭ-400» = «лсэ400»; «RU.З2001» = «RU.32001» (различие написания сообщается отдельно)."""
    s = unicodedata.normalize("NFC", "" if s is None else str(s))
    return "".join(_fold_char(c) for c in strip_separators(s))


def raw_spelling_diffs(a, b):
    """Позиции, где дословные написания различаются символами одинакового начертания (после удаления
    разделителей). -> список (позиция, символ_a, символ_b). Пусто, если различий такого рода нет или длины разные."""
    sa, sb = strip_separators(a), strip_separators(b)
    if len(sa) != len(sb):
        return []
    out = []
    for i, (x, y) in enumerate(zip(sa, sb)):
        if x != y and x.upper() != y.upper() and _fold_char(x) == _fold_char(y):
            out.append((i, x, y))
        elif x != y and x.upper() == y.upper():
            continue
    return out


def char_name(c):
    try:
        nm = unicodedata.name(c)
    except ValueError:
        nm = "?"
    script = "кириллица" if "CYRILLIC" in nm else ("латиница" if "LATIN" in nm else ("цифра" if c.isdigit() else "знак"))
    return f"«{c}» (U+{ord(c):04X}, {script})"


_STD_KINDS = ["ГОСТ Р МЭК", "ГОСТ Р ИСО", "ГОСТ Р ЕН", "ГОСТ IEC", "ГОСТ ISO", "ГОСТ МЭК", "ГОСТ Р", "ГОСТ",
              "СНиП", "СП", "СТО", "ТУ", "РД", "ПУЭ"]
_STD_RE = re.compile(r"^\s*(" + "|".join(re.escape(k).replace(r"\ ", r"\s*") for k in _STD_KINDS) + r")\s*(.*?)\s*$",
                     re.I)


def parse_standard(s):
    """«ГОСТ 31996-2012» -> {'kind': 'ГОСТ', 'number': '31996', 'year': '2012'}; ТУ/СТО — номер целиком.
    None, если обозначение не распознано."""
    if s is None:
        return None
    t = unicodedata.normalize("NFC", str(s)).replace(" ", " ")
    t = re.sub(r"[«\"].*$", "", t)  # название стандарта в кавычках не участвует
    m = _STD_RE.match(t)
    if not m:
        return None
    kind = re.sub(r"\s+", " ", m.group(1).upper()).replace("СНИП", "СНиП")
    rest = m.group(2).strip().rstrip(".,;")
    if not rest:
        return None
    rest = re.sub(r"[‐-—−]", "-", rest)
    rest = re.sub(r"\s+", "", rest)
    year = ""
    number = rest
    if kind.startswith("ГОСТ") or kind == "СНиП":
        mm = re.fullmatch(r"(.+?)-(\d{2}|\d{4})", rest)
        if mm:
            number, year = mm.group(1), mm.group(2)
    elif kind == "СП":
        mm = re.fullmatch(r"(.+)\.(\d{4})", rest)
        if mm:
            number, year = mm.group(1), mm.group(2)
    return {"kind": kind, "number": norm_code(number), "year": year}


def norm_text(s):
    s = unicodedata.normalize("NFKC", "" if s is None else str(s).replace("№", " "))
    s = s.casefold().replace("ё", "е")
    s = re.sub(r"[«»\"“”„']", "", s)
    s = re.sub(r"[‐-—−]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


# Единицы: единица -> (размерность, множитель к базовой). Базовые: м, м2, м3, кг, шт, компл.
UNITS = {
    "мм": ("длина", Decimal("0.001")), "см": ("длина", Decimal("0.01")), "дм": ("длина", Decimal("0.1")),
    "м": ("длина", Decimal(1)), "пм": ("длина", Decimal(1)), "м.п.": ("длина", Decimal(1)), "мп": ("длина", Decimal(1)),
    "км": ("длина", Decimal(1000)), "100м": ("длина", Decimal(100)),
    "м2": ("площадь", Decimal(1)), "кв.м": ("площадь", Decimal(1)), "100м2": ("площадь", Decimal(100)),
    "м3": ("объём", Decimal(1)), "куб.м": ("объём", Decimal(1)), "100м3": ("объём", Decimal(100)),
    "г": ("масса", Decimal("0.001")), "кг": ("масса", Decimal(1)), "т": ("масса", Decimal(1000)),
    "шт": ("штуки", Decimal(1)), "шт.": ("штуки", Decimal(1)),
    "компл": ("комплекты", Decimal(1)), "компл.": ("комплекты", Decimal(1)), "комплект": ("комплекты", Decimal(1)),
}


def norm_unit(u):
    if u is None:
        return ""
    s = unicodedata.normalize("NFKC", str(u)).casefold().replace(" ", "").replace("²", "2").replace("³", "3")
    return s


def parse_quantity(value_raw, unit_raw=None):
    """-> (значение в базовой единице, размерность, нормализованная единица, ошибка)."""
    v = "" if value_raw is None else str(value_raw).strip()
    u = unit_raw
    if not u:
        m = re.fullmatch(r"([+-]?[\d\s .,]+)\s*([^\d\s].*)?", v)
        if not m:
            return None, None, "", f"не удалось выделить число из «{value_raw}»"
        v, u = m.group(1), m.group(2)
    num, err = to_decimal(v)
    if err or num is None:
        return None, None, "", err or "нет числа"
    un = norm_unit(u)
    if un not in UNITS:
        return None, None, un, f"неизвестная единица «{u}»" if u else "единица не указана"
    dim, k = UNITS[un]
    return num * k, dim, un, None


def normalize_value(value_type, value_raw, unit_raw=None, vocab=None, attribute=None):
    """-> dict(value_norm, unit_norm, qty_base, dim, method, error). vocab: {(attribute, вариант_norm): каноническое}."""
    r = {"value_norm": None, "unit_norm": "", "qty_base": None, "dim": "", "method": value_type, "error": ""}
    if value_type == "code":
        r["value_norm"] = norm_code(value_raw)
    elif value_type == "standard":
        st = parse_standard(value_raw)
        if st:
            r["value_norm"] = f"{st['kind']}|{st['number']}|{st['year']}"
        else:
            r["value_norm"] = norm_code(value_raw)
            r["method"] = "standard→code"
            r["error"] = "обозначение нормативного документа не распознано; сравнение как кода"
    elif value_type == "date":
        d, err = parse_date(value_raw)
        r["value_norm"] = d.isoformat() if d else None
        r["error"] = err or ""
    elif value_type == "number":
        d, err = to_decimal(value_raw)
        r["value_norm"] = fmt_dec(d) if d is not None else None
        r["error"] = err or ""
    elif value_type == "quantity":
        q, dim, un, err = parse_quantity(value_raw, unit_raw)
        r.update(qty_base=fmt_dec(q) if q is not None else None, dim=dim or "", unit_norm=un, error=err or "")
        r["value_norm"] = f"{fmt_dec(q)} {dim}" if q is not None else None
    elif value_type == "enum":
        key = norm_text(value_raw)
        canonical = (vocab or {}).get((attribute, key))
        r["value_norm"] = canonical
        if canonical is None:
            r["error"] = "значение отсутствует в утверждённом словаре эквивалентов"
    elif value_type == "text":
        r["value_norm"] = norm_text(value_raw)
    else:
        r["error"] = f"неизвестный тип значения «{value_type}»"
    return r


def compare(value_type, a, b, tolerance=None):
    """Сравнение двух фактов (строки fact). -> (результат, пояснение);
    результат: РАВНО | РАЗЛИЧНО | НЕИЗВЕСТНО | НЕСОПОСТАВИМО."""
    if value_type != b["value_type"] or value_type != a["value_type"]:
        return "НЕСОПОСТАВИМО", f"разные типы значений ({a['value_type']} / {b['value_type']})"
    if value_type == "quantity":
        if a["qty_base"] is None or b["qty_base"] is None:
            return "НЕИЗВЕСТНО", "количество не распознано"
        if a["dim"] != b["dim"]:
            return "НЕСОПОСТАВИМО", (f"единицы разной размерности: «{a['unit_raw'] or a['unit_norm']}» "
                                     f"({a['dim']}) и «{b['unit_raw'] or b['unit_norm']}» ({b['dim']}); "
                                     f"пересчёт без утверждённого коэффициента невозможен")
        qa, qb = Decimal(a["qty_base"]), Decimal(b["qty_base"])
        tol = Decimal(str(tolerance)) if tolerance else Decimal(0)
        if abs(qa - qb) <= tol:
            return "РАВНО", ""
        return "РАЗЛИЧНО", f"{fmt_dec(qa)} и {fmt_dec(qb)} (базовая единица, {a['dim']}), разница {fmt_dec(qa - qb)}"
    if a["value_norm"] is None or b["value_norm"] is None:
        why = a.get("norm_error") or b.get("norm_error") or "значение не нормализовано"
        return "НЕИЗВЕСТНО", why
    if value_type == "text":
        if a["value_norm"] == b["value_norm"]:
            return "РАВНО", ""
        return "НЕИЗВЕСТНО", "свободный текст различается; эквивалентность смысла не установлена"
    if value_type == "standard":
        pa, pb = a["value_norm"].split("|"), b["value_norm"].split("|")
        if len(pa) == 3 and len(pb) == 3:
            if pa == pb:
                return "РАВНО", ""
            if pa[:2] == pb[:2]:
                if not pa[2] or not pb[2]:
                    return "НЕИЗВЕСТНО", "в одном из обозначений не указан год (редакция)"
                return "РАЗЛИЧНО", f"тот же документ, разные редакции: {pa[2]} и {pb[2]}"
            return "РАЗЛИЧНО", "разные нормативные документы"
    if a["value_norm"] == b["value_norm"]:
        return "РАВНО", ""
    return "РАЗЛИЧНО", ""
