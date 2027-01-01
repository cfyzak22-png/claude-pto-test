"""Детерминированные редакционные проверки текста.

У каждого правила: код, назначение, методы чтения, при которых правило надёжно (OCR сам выбирает начертание
символа, поэтому правила о кириллице/латинице по OCR не запускаются), встроенные исключения и контрольные примеры
«должно сработать» / «не должно сработать» (используются тестами). Дополнительные исключения —
profiles/text_exceptions.json (регулярные выражения по слову, в котором найдено срабатывание).
Орфография по словарю на этапе P0.1 НЕ проверяется (нужен словарь — этап P1)."""
import json, re
from pathlib import Path
from .normalize import norm_text, char_name
from .intake import new_run

L = "A-Za-zА-Яа-яЁё"
RELIABLE_CHARS = ("docx_родной", "текстовый_слой", "человек")
RELIABLE_SPACING = ("docx_родной", "человек")
RELIABLE_ANY = ("docx_родной", "текстовый_слой", "человек", "ocr", "визуально_модель", "визуально_модель_слепое")

UNITS_RE = r"(?:мм2|мм²|м2|м²|м3|м³|мм|см|км|кВт|кВ|МОм|Ом|кг|°С|°C|м)"  # однобуквенные А, В, т не проверяются: «Блок 6А»


class Rule:
    def __init__(self, code, title, methods, finder, pos, neg):
        self.code, self.title, self.methods, self.finder = code, title, methods, finder
        self.examples_positive, self.examples_negative = pos, neg


def _mixed_script(text):
    out = []
    for m in re.finditer(r"\S+", text):
        tok = m.group(0)
        if re.search(r"\d", tok):
            continue  # коды и номера — только сверкой с первоисточником (RAW_SPELLING)
        for w in re.finditer(f"[{L}]+", tok):
            s = w.group(0)
            if len(s) >= 3 and re.search("[A-Za-z]", s) and re.search("[А-Яа-яЁё]", s):
                lat = "".join(c for c in s if re.match("[A-Za-z]", c))
                out.append((m.start() + w.start(), m.start() + w.end(),
                            f"в слове «{s}» смешаны кириллица и латиница (латинские: {', '.join(char_name(c) for c in lat)})",
                            "заменить латинские буквы кириллическими"))
    return out


def _digit_homoglyph(text):
    out = []
    for m in re.finditer(r"(?<=[\d.])([ЗОоOoIl])(?=\d)|(?<=\d)([ЗОоOoIl])(?=[\d.])", text):
        i = m.start()
        c = text[i]
        prev, nxt = text[i - 1] if i else "", text[i + 1] if i + 1 < len(text) else ""
        if re.match(f"[{L}]", prev) or re.match(f"[{L}]", nxt):
            continue
        tok = re.search(r"\S*$", text[:i]).group(0) + re.match(r"\S*", text[i:]).group(0)
        if len(re.findall(r"\d", tok)) < 2:
            continue
        right = {"З": "3", "О": "0", "о": "0", "O": "0", "o": "0", "I": "1", "l": "1"}[c]
        out.append((i, i + 1, f"в числовой части «{tok}» буква {char_name(c)} вместо цифры «{right}»",
                    f"заменить {char_name(c)} на цифру «{right}»"))
    return out


def _quotes(text):
    out = []
    o, c = text.count("«"), text.count("»")
    if o != c:
        pos = text.rfind("»") if c > o else text.rfind("«")
        out.append((pos, pos + 1, f"непарные кавычки: открывающих «{o}», закрывающих «{c}»",
                    "удалить лишнюю или добавить недостающую кавычку"))
    for m in re.finditer(r"«\s*»", text):
        out.append((m.start(), m.end(), "пустые кавычки", "удалить пустые кавычки"))
    if text.count('"') % 2:
        p = text.rfind('"')
        out.append((p, p + 1, "нечётное число прямых кавычек", "проверить кавычки"))
    return out


def _double_space(text):
    return [(m.start(), m.end(), "двойной пробел", "оставить один пробел")
            for m in re.finditer(r"(?<=\S) {2,}(?=\S)", text)]


def _repeat_word(text):
    out = []
    for m in re.finditer(rf"(?<![{L}\d])([{L}]+)\s+(\1)(?![{L}\d])", text, re.I):
        out.append((m.start(), m.end(), f"повтор слова «{m.group(1)}»", "удалить повтор"))
    return out


def _repeat_char(text):
    out = []
    for m in re.finditer(rf"([{L}])\1{{2,}}", text):
        word = re.search(rf"[{L}]*$", text[:m.start()]).group(0) + re.match(rf"[{L}]*", text[m.start():]).group(0)
        if re.fullmatch(r"[IVXLCDM]+", word) or re.fullmatch(r"[хХxX]+", m.group(0)) or word.isupper():
            continue  # римские числа, заполнители, аббревиатуры (ООО, ВВВ) — не опечатки
        out.append((m.start(), m.end(), f"повтор буквы «{m.group(1)}» в слове «{word}»", "проверить написание"))
    return out


def _num_unit(text):
    out = []
    for m in re.finditer(rf"(?<![\d.,])(\d+(?:[.,]\d+)?)({UNITS_RE})(?![{L}\d])", text):
        i = m.start()
        prev = text[i - 1] if i else ""
        if prev and (re.match(f"[{L}]", prev) or prev in "хx×*Ø∅⌀/-–—_"):
            continue  # часть обозначения: 5х240, Ø160мм, ВВГ3х2,5, ЛСЭ-400
        out.append((m.start(), m.end(), f"нет пробела между числом и единицей: «{m.group(0)}»",
                    f"«{m.group(1)} {m.group(2)}»"))
    return out


def _spaced_hyphen(text):
    return [(m.start(), m.end(), "дефис с пробелами вместо тире", "заменить на тире «–» или «—»")
            for m in re.finditer(rf"(?<=[{L})»]) - (?=[{L}«(])", text)]


def _date_invalid(text):
    import datetime
    out = []
    for m in re.finditer(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\d.]\d)", text):
        d, mo, y = map(int, m.groups())
        try:
            datetime.date(y, mo, d)
        except ValueError:
            out.append((m.start(), m.end(), f"несуществующая дата «{m.group(0)}»", "проверить дату по первоисточнику"))
    return out


def _std_format(text):
    out = []
    for m in re.finditer(r"(?<![A-Za-zА-Яа-яЁё])(ГОСТ|СНиП|СП|ТУ|СТО)(?=\d)", text):
        out.append((m.start(), m.end() + 1, f"нет пробела после «{m.group(1)}»", f"«{m.group(1)} …»"))
    for m in re.finditer(r"(?<![A-Za-zА-Яа-яЁё])ГОСТР(?=[\s\d])", text):
        out.append((m.start(), m.end(), "«ГОСТР» без пробела", "«ГОСТ Р»"))
    for m in re.finditer(r"(?<![A-Za-zА-Яа-яЁё])(ГОСТ(?: Р)?(?: МЭК| ИСО| IEC| ISO)? [\d.]+)[–—](\d{2}|\d{4})(?!\d)", text):
        out.append((m.start(), m.end(), f"тире вместо дефиса перед годом: «{m.group(0)}»", f"«{m.group(1)}-{m.group(2)}»"))
    return out


RULES = [
    Rule("TXT_MIXED_SCRIPT_WORD", "смешение кириллицы и латиницы в слове", RELIABLE_CHARS, _mixed_script,
         ["Прокладка кабeля в траншее", "Монтаж лoтка"],
         ["Кабель ВБбШв 5×240", "сертификат РОСС RU.32001.04ИБФ1.ОСП28.56845", "ЕАЭС RU C-RU.АГ67.В.00293/25",
          "Wi Fi", "IP54 корпус", "ГОСТ Р МЭК 61386.1-2014", "ООО «Связьстройдеталь»", "PVC и ПНД"]),
    Rule("TXT_DIGIT_HOMOGLYPH", "буква вместо цифры в числовой части", RELIABLE_CHARS, _digit_homoglyph,
         ["РОСС RU.З2001.04ИБФ1", "партия 1О5", "№ 2O25"],
         ["РОСС RU.32001.04ИБФ1.ОСП28.56845", "ЕАЭС RU C-RU.АГ67.В.00293/25", "оси О-1", "Блок 6 ОСП28",
          "ГОСТ 31996-2012", "RU.HE06.H19311", "5х240", "ООО «Япроект»"]),
    Rule("TXT_QUOTES", "непарные или пустые кавычки", RELIABLE_CHARS, _quotes,
         ["Приказ «О назначении» » ответственного", "письмо «» от 01.10.2026", "ООО «ИНТЕРЬЕР"],
         ["ООО «ИНТЕРЬЕР»", "ООО «Компания «ИНТЕРЬЕР»»", "«ГОСТ 31996-2012 «Кабели силовые…»»"]),
    Rule("TXT_DOUBLE_SPACE", "двойной пробел", RELIABLE_SPACING, _double_space,
         ["Прокладка  кабеля"], ["Прокладка кабеля", "Прокладка кабеля\n  в траншее"]),
    Rule("TXT_REPEAT_WORD", "повтор слова", RELIABLE_CHARS, _repeat_word,
         ["прокладка кабеля в в траншее", "кабель кабель ВБбШв"],
         ["1 1 этаж", "в т. ч.", "ВВ ВВГ", "Блок 6 Блок 6А"]),
    Rule("TXT_REPEAT_CHAR", "повтор буквы три раза и более", RELIABLE_CHARS, _repeat_char,
         ["Проклаааадка"], ["раздел III", "XXX", "ххх", "ВВГ", "ООО «Связь»"]),
    Rule("TXT_NUM_UNIT_SPACE", "нет пробела между числом и единицей", RELIABLE_CHARS, _num_unit,
         ["напряжение 0,66 и 3кВ", "глубина 700мм"],
         ["5х240", "Ø160мм", "ЛСЭ-400", "ГОСТ 31996-2012", "ВВГнг 3х2,5", "200х100мм", "0,4 кВ", "КЛ-0,4кВ",
          "лист 7", "ТУ 22.21.29-24-48379463-2023", "ПУЭ гл. 2.3", "Блок 6А", "корпус 2В"]),
    Rule("TXT_SPACED_HYPHEN", "дефис с пробелами вместо тире", RELIABLE_CHARS, _spaced_hyphen,
         ["Кабель - ВБбШв"], ["ГОСТ 31996-2012", "1 - 5", "Д-RU", "ЛСЭ-400", "Кабель – ВБбШв"]),
    Rule("TXT_DATE_INVALID", "несуществующая дата", RELIABLE_ANY, _date_invalid,
         ["от 31.02.2026", "до 15.13.2026"],
         ["от 02.10.2026г.", "СП 48.13330.2019", "ТУ 22.21.29-24-48379463-2023", "ГОСТ Р 21.101-2026",
          "версия 1.2.2024"]),
    Rule("TXT_STD_FORMAT", "оформление обозначения нормативного документа", RELIABLE_CHARS, _std_format,
         ["ГОСТ31996-2012", "ГОСТР 51872-2024", "ГОСТ 31996—2012"],
         ["ГОСТ 31996-2012", "ГОСТ Р 51872-2024", "СП 48.13330.2019", "ГОСТ Р МЭК 61386.1-2014",
          "ТУ 22.21.29-24-48379463-2023", "СТО 92082566-002-2021", "ГОСТ 8736-93"]),
]
RULE_CODES = tuple(r.code for r in RULES)


def load_exceptions(path=None):
    p = Path(path) if path else Path(__file__).resolve().parent.parent / "profiles" / "text_exceptions.json"
    if not p.is_file():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {k: [re.compile(x) for x in v] for k, v in data.get("исключения", {}).items()}


def _word_at(text, a, b):
    s = a
    while s > 0 and not text[s - 1].isspace():
        s -= 1
    e = b
    while e < len(text) and not text[e].isspace():
        e += 1
    return text[s:e]


def find(rule, text, exceptions=None):
    """Срабатывания правила в тексте с учётом исключений: [(начало, конец, пояснение, исправление)]."""
    ex = (exceptions or {}).get(rule.code, []) + (exceptions or {}).get("*", [])
    out = []
    for a, b, det, fix in rule.finder(text):
        w = _word_at(text, a, b)
        if any(rx.search(w) for rx in ex):
            continue
        out.append((a, b, det, fix))
    return out


def run(store, actor="система", exceptions_path=None):
    """Проверить все текстовые блоки текущих версий документов. -> (run_id, предложения, сводка)."""
    from .crosscheck import scope_for
    exc = load_exceptions(exceptions_path)
    blocks = store.q("SELECT tb.*, d.lineage_key FROM text_block tb JOIN docversion dv ON dv.id=tb.docversion_id "
                     "JOIN document d ON d.id=dv.document_id WHERE d.current_dv=tb.docversion_id ORDER BY tb.id")
    props, skipped = [], 0
    for tb in blocks:
        text = tb["text_raw"]
        for rule in RULES:
            if tb["method"] not in rule.methods:
                skipped += 1
                continue
            counts = {}
            for a, b, det, fix in find(rule, text, exc):
                ctx = norm_text(text[max(0, a - 40):a])[-30:]
                k = (ctx,)
                counts[k] = counts.get(k, 0) + 1
                snippet = text[max(0, a - 25):min(len(text), b + 25)]
                props.append({
                    "rule": rule.code, "kind": "editorial",
                    "anchor": {"rule": rule.code, "lineages": [tb["lineage_key"]], "field": tb["field_path"] or tb["zone"],
                               "subject": "", "attribute": "", "ctx": f"{ctx}#{counts[k]}"},
                    "facts": [], "evidence": [], "text_blocks": [tb["id"]], "basis_id": None, "conclusion": "C-det",
                    "priority": "редакционное", "audience": "подрядчик",
                    "title": det[:1].upper() + det[1:], "question": "", "fix_text": fix, "fix_values": [],
                    "quote": text[a:b], "context": snippet, "series_key": f"{tb['lineage_key']}|{rule.code}",
                    "notes": [], "docversions": [tb["docversion_id"]]})
    with store.tx("rules", actor):
        rid = new_run(store, "rules", actor, {"правил": len(RULES)}, scope_for(store, RULE_CODES))
    return rid, props, {"предложений": len(props), "блоков": len(blocks), "пропущено_правило_ненадёжно": skipped}
