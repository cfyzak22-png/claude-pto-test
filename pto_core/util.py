"""Общие функции. Часть перенесена из Claude ПТО 1.3.5 (_common/pto_common.py) без изменения поведения:
sha256_file, is_inside, safe_cell, parse_date, to_decimal, атомарная запись."""
import csv, datetime, hashlib, io, json, os, re, tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path


class PtoError(Exception):
    """Ошибка запуска или данных: код выхода 2, сообщение для пользователя."""
    def __init__(self, msg, code=2):
        super().__init__(msg)
        self.code = code


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def canon(obj):
    """Каноническая JSON-строка: ключи по порядку, без пробелов, кириллица как есть."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def is_inside(base, target):
    """True, если target (после разрешения .. и ссылок) лежит внутри base или совпадает с ним."""
    b, t = Path(base).resolve(), Path(target).resolve()
    return t == b or b in t.parents


def check_separate(work_dir, *inputs):
    """Папка проверки/результатов не может лежать внутри исходной папки и не может её содержать."""
    w = Path(work_dir).resolve()
    for r in inputs:
        if r is None or str(r) == "":
            continue
        r = Path(r).resolve()
        root = r.parent if r.is_file() else r
        if is_inside(root, w):
            raise PtoError(f"папка «{w}» находится внутри исходной папки «{root}»: исходники только читаются, "
                           f"результаты должны лежать отдельно")
        if is_inside(w, root):
            raise PtoError(f"исходная папка «{root}» находится внутри папки проверки «{w}»: выберите другую папку")
    return w


class InputGuard:
    """SHA-256 входных файлов до работы; changed() — какие изменились к концу работы (из 1.3.5)."""
    def __init__(self, paths):
        self.before = {}
        for p in paths:
            if p and Path(p).is_file():
                self.before[str(Path(p).resolve())] = sha256_file(p)

    def changed(self):
        return [p for p, h in self.before.items() if not Path(p).is_file() or sha256_file(p) != h]


def atomic_write_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def safe_cell(v):
    """Защита от формул Excel (=, +, -, @ в начале ячейки) — из 1.3.5."""
    if v is None:
        return ""
    s = str(v)
    if s and (s[0] in "=@\t\r" or (s[0] in "+-" and not re.fullmatch(r"[+-]?[\d\s.,]+", s))):
        return "'" + s
    return s


def write_csv(path, rows, fields):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, delimiter=";", extrasaction="ignore", lineterminator="\r\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: safe_cell(r.get(k, "")) for k in fields})
    atomic_write_bytes(path, buf.getvalue().encode("utf-8-sig"))


def write_json(path, data):
    atomic_write_bytes(path, json.dumps(data, ensure_ascii=False, indent=2, default=str).encode("utf-8"))


def read_json(path):
    p = Path(path)
    if not p.is_file():
        raise PtoError(f"файл не найден: {p}")
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise PtoError(f"{p.name}: некорректный JSON ({e})")


_MONTHS = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7,
           "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12}


def parse_date(v):
    """-> (date | None, ошибка | None). Форматы: ГГГГ-ММ-ДД, ДД.ММ.ГГГГ (также / и -), «05» марта 2024 г.
    Двузначный год не принимается (из 1.3.5). Допускается суффикс «г.»."""
    if v is None:
        return None, None
    if isinstance(v, datetime.datetime):
        return v.date(), None
    if isinstance(v, datetime.date):
        return v, None
    s = str(v).strip()
    if not s:
        return None, None
    s2 = re.sub(r"\s*(?:г\.?|года)$", "", s)
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?", s2)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", s2)
        if m:
            d, mo, y = map(int, m.groups())
        else:
            # в реальных АОСР по форме 344/пр встречается повтор кавычки: «« 28 » » сентября 2026 г.»
            m = re.fullmatch(r"[«\"“]?\s*(\d{1,2})\s*(?:[»\"”]\s*){0,2}\s+([А-Яа-яЁё]+)\s+(\d{4})", s2)
            if m and m.group(2).lower() in _MONTHS:
                d, mo, y = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
            else:
                if re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{2}", s2):
                    return None, f"двузначный год в дате «{s}» не принимается"
                return None, f"не удалось распознать дату «{s}»"
    try:
        return datetime.date(y, mo, d), None
    except ValueError:
        return None, f"несуществующая дата «{s}»"


def to_decimal(v):
    """-> (Decimal | None, ошибка | None). «1 234,56», «1234.56», «1.234,56», «1,234.56» (из 1.3.5)."""
    if v is None:
        return None, None
    if isinstance(v, Decimal):
        return v, None
    if isinstance(v, bool):
        return None, "логическое значение вместо числа"
    if isinstance(v, (int, float)):
        v = format(v, ".15g")
    s = str(v).strip().replace(" ", "").replace(" ", "").replace(" ", "")
    if not s:
        return None, None
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s:
        s = s.replace(",", ".")
    if s.count(".") > 1:
        return None, f"некорректное число «{v}»"
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None, f"некорректное число «{v}»"
    if not d.is_finite():
        return None, f"некорректное число «{v}»"
    return d, None


def fmt_dec(d):
    if d is None or d == "":
        return ""
    s = format(Decimal(d).normalize(), "f")
    return s


def today():
    return datetime.date.today().isoformat()


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")
