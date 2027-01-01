"""Извлечение реквизитов логических документов с происхождением каждого значения.

Значение: {"value", "raw", "page", "zone", "bbox", "lines", "method", "confidence", "quote", "needs_visual",
"visual_reason", "файл", "sha256"}.
  value — нормализованное значение или None, если прочитать надёжно нельзя (неопределённость не заполняется
  догадкой; причина — в «why»); raw — как прочитано; quote — ТОЧНЫЙ текст строки (или диапазона строк «lines»),
  в котором находится значение (P1A02: цитата не может относиться к другому значению);
  needs_visual — ЛЮБОЕ значение, прочитанное OCR (P1A01: OCR вставляет и теряет слова и в наименованиях, а не
  только в номерах; низкая уверенность не превращается в достоверный факт), и значение строки с уверенностью ниже
  порога. Отметка снимается только сверкой с оригиналом (ядро: F3) — не высокой уверенностью OCR.
Несколько разных значений одного вида в документе (кабели, ленты, длины проекта — P1A03) не сводятся к
последнему найденному: сохраняются все с местом и контекстом, единичное значение — только если оно одно."""
import re
from .segment import norm, LAT2CYR, CODE, _aosr_title, _heading

MONTHS = {m: i for i, m in enumerate(["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
                                      "сентября", "октября", "ноября", "декабря"], 1)}
DATE = r"(\d{2})\s?\.\s?(\d{2})\s?\.\s?(\d{4})"
# OCR теряет точки между частями даты («31.01 2030»): для OCR допускается пробел вместо точки; значение — с пометкой ВИЗ
DATE_OCR = r"(\d{2})\s?[.\s]\s?(\d{2})\s?[.\s]\s?(\d{4})"
QKIND = r"(сертификат\s+соответствия|декларация\s+о\s+соответствии|паспорт|информационное\s+письмо)"
RELIABLE_METHODS = ("текстовый_слой", "docx", "xlsx")
LOW_CONF = 0.90          # строка цифрового слоя ниже порога (не бывает) или OCR — всегда ВИЗ
MAT_KIND = (("кабель", r"\bкабел[ьяи]"), ("лента", r"\bлент[аы]"), ("песок", r"\bпес[оо]?к|\bпеска\b"),
            ("труба", r"\bтруб[аы]"), ("муфта", r"\bмуфт[аы]"))
MARK_CABLE = r"([А-ЯA-Z][А-Яа-яA-Za-z]{1,9}(?:нг(?:\([А-Яа-яA-Za-z]+\))?(?:-[A-Za-zА-Яа-я]+)?)?\s+\d+\s*[хx×]\s*\d+(?:[.,]\d+)?)"
MARK_TAPE = r"(ЛСЭ[-‐–]?\s?\d+)"


def material_kind(text):
    t = norm(text).casefold()
    for k, rx in MAT_KIND:
        if re.search(rx, t):
            return k
    return None


def _flat(doc):
    """Строки документа с номером страницы (номер строки на странице — «idx», присваивается читателем)."""
    out = []
    for p in doc["pages"]:
        for i, l in enumerate(p["lines"]):
            out.append(dict(l, page=p["page"], idx=l.get("idx", i)))
    return out


def _bbox_union(lines):
    bs = [l.get("bbox") for l in lines if l.get("bbox")]
    if not bs or len({l["page"] for l in lines}) > 1:
        return None
    return [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]


def _zone(lines):
    l0 = lines[0]
    if len(lines) == 1:
        return l0.get("zone") or (f"рамка {l0['bbox']}" if l0.get("bbox") else "")
    if all(l.get("zone") for l in lines) and not any(l.get("bbox") for l in lines):
        return " + ".join(l["zone"] for l in lines)
    return f"строки {lines[0]['idx'] + 1}–{lines[-1]['idx'] + 1} стр. {l0['page']}, рамка {_bbox_union(lines)}"


def val(value, line, file_info, raw=None, kind="текст", lines=None):
    """Значение с происхождением. lines — диапазон строк, если значение занимает несколько строк (цитата —
    их текст через пробел, дословно)."""
    ls = lines or [line]
    method = ls[0]["method"]
    ocr = any(l["method"] not in RELIABLE_METHODS for l in ls)
    conf = min(l["conf"] for l in ls)
    reason = []
    if ocr:
        reason.append("прочитано OCR — значение требует сверки с изображением")
    if conf < LOW_CONF and not ocr:
        reason.append(f"уверенность чтения {conf}")
    return {"value": value, "raw": raw if raw is not None else value, "kind": kind, "page": ls[0]["page"],
            "zone": _zone(ls), "bbox": _bbox_union(ls) if len(ls) > 1 else ls[0].get("bbox"),
            "lines": [[l["page"], l["idx"]] for l in ls], "method": method, "confidence": conf,
            "quote": " ".join(l["text"] for l in ls), "needs_visual": bool(reason), "visual_reason": "; ".join(reason),
            "файл": file_info["файл"], "sha256": file_info["sha256"]}


def undefined(why, line=None, file_info=None, **extra):
    d = {"value": None, "why": why, **extra}
    if line and file_info:
        d.update({"page": line["page"], "quote": line["text"], "method": line["method"], "confidence": line["conf"],
                  "lines": [[line["page"], line.get("idx", 0)]], "zone": _zone([line]),
                  "файл": file_info["файл"], "sha256": file_info["sha256"]})
    return d


ITEM_TITLE = {"1": "К освидетельствованию предъявлены следующие работы", "2": "Работы выполнены по проектной документации",
              "3": "При выполнении работ применены", "4": "Предъявлены документы",
              "7": "Разрешается производство последующих работ"}


def blank(text):
    """Пусто по существу: нет букв и цифр (пробелы, знаки препинания, подчёркивания)."""
    return not re.search(r"[0-9A-Za-zА-Яа-яЁё]", text or "")


def not_filled(no, it, fi):
    """Пункт АОСР присутствует, но не заполнен (P1-MVP.4.2): «не заполнено» с местом пункта — не факт с пустым
    значением. Нарушением не считается: нужно ли заполнение, решает инженер."""
    d = undefined(f"п. {no} «{ITEM_TITLE.get(no, '')}» не заполнен", it["lines"][0], fi)
    d.update(не_заполнено=True, пункт=no)
    return d


def code(s):
    """Номер документа/марка: пробелы внутри кода убираются (OCR вставляет их), начертание сохраняется."""
    s = norm(s).strip(" .,;")
    return re.sub(r"\s*([./\-])\s*", r"\1", s)


WORD_DATE = r"«\s*(\d{1,2})\s*»\s*»?\s*([а-я]+)\s+(\d{4})"


def word_dates(s):
    """Даты вида «« 28 » сентября 2026 г.» (форма 344/пр; в тексте бывает лишняя «»»): [(дд.мм.гггг, начало, конец)]."""
    out = []
    for m in re.finditer(WORD_DATE, s):
        if m.group(2) in MONTHS:
            out.append((f"{int(m.group(1)):02d}.{MONTHS[m.group(2)]:02d}.{m.group(3)}", m.start(), m.end()))
    return out


def date_of(s):
    m = re.search(DATE, s)
    return f"{m.group(1)}.{m.group(2)}.{m.group(3)}" if m else None


class Span:
    """Текст нескольких строк с отображением позиции символа на строку (для точных цитат значений)."""
    def __init__(self, lines, first_text=None):
        self.lines, self.text, self.starts = lines, "", []
        for i, l in enumerate(lines):
            t = first_text if (i == 0 and first_text is not None) else l["text"]
            if self.text:
                self.text += " "
            self.starts.append((len(self.text), i, t))
            self.text += t
        # смещение первой строки, если её текст укорочен (first_text — хвост строки)
        self.offset0 = len(lines[0]["text"]) - len(first_text) if (lines and first_text is not None) else 0

    def lines_of(self, a, b):
        """Строки, на которые приходится фрагмент [a, b)."""
        out = []
        for k, (s, i, t) in enumerate(self.starts):
            e = s + len(t)
            if s < b and e > a:
                out.append(self.lines[i])
        return out or self.lines[:1]


def span_val(value, sp, a, b, fi, kind="текст", raw=None):
    ls = sp.lines_of(a, b)
    v = val(value, ls[0], fi, raw=raw, kind=kind, lines=ls if len(ls) > 1 else None)
    # смещение значения в его первой строке — точное место даже при повторе того же текста в строке
    for s0, i, t in sp.starts:
        if sp.lines[i] is ls[0] and 0 <= a - s0 < len(t):
            v["char_start"] = a - s0
            break
    return v


def _items(lines):
    """Пункты АОСР «1. …»–«7. …» с продолжением на следующих строках."""
    items, cur, cap = {}, None, False
    for l in lines:
        t = l["text"].strip()
        if cap:
            cap = ")" not in t      # подпись продолжается до закрывающей скобки
            continue
        if t.startswith("(") and cur:
            # подстрочная подпись графы формы «(наименование скрытых работ)» — не текст пункта; подпись может
            # занимать несколько строк до закрывающей скобки
            cap = t.count("(") > t.count(")")
            continue
        m = re.match(r"^\s*([1-7])\s*\.\s*(?=[А-ЯЁA-Zа-яё])(.*)$", l["text"])
        if m:
            cur = m.group(1)
            items[cur] = {"head": m.group(2), "lines": [l]}
        elif cur and not re.match(r"^(Представитель|Приложения|Акт составлен|Дополнительные сведения)", l["text"]):
            items[cur]["lines"].append(l)
        else:
            cur = None
    for it in items.values():
        it["span"] = Span(it["lines"])
        it["text"] = it["span"].text
    return items


def _after(sp, rx):
    """Позиция после первого совпадения rx (или 0) в тексте пункта, без начального «N. »."""
    m0 = re.match(r"^\s*[1-7]\s*\.\s*", sp.text)
    base = m0.end() if m0 else 0
    m = re.search(rx, sp.text[base:])
    return base + (m.end() if m else 0)


def aosr(doc, fi):
    L = _flat(doc)
    f = {}
    ti = _aosr_title([l["text"] for l in L])
    for i, l in enumerate(L):
        if i == ti or (ti is None and re.search(r"акт\s+освидетельствования\s+скрытых\s+работ", l["text"], re.I)):
            for j in range(i, min(i + 5, len(L))):
                m = re.search(r"№\s*([0-9А-Яа-я\-/]+)", L[j]["text"])
                if m:
                    f["номер"] = val(m.group(1), L[j], fi, kind="номер")
                    break
            break
    for l in (L[ti:ti + 6] if ti is not None else L):
        m = re.search(r"«\s*(\d{1,2})\s*»\s*([а-я]+)\s+(\d{4})", l["text"])
        if m and m.group(2) in MONTHS:
            f["дата"] = val(f"{int(m.group(1)):02d}.{MONTHS[m.group(2)]:02d}.{m.group(3)}", l, fi, raw=m.group(0), kind="дата")
            break
    for i, l in enumerate(L[:15]):
        m = re.match(r"^\s*Объект\s+капитального\s+строительства\s*:\s*(.*)$", l["text"], re.I)
        if m:
            ls = [l]
            for nx in L[i + 1:i + 4]:   # перенос названия на следующие строки — до следующего реквизита «…:»
                if ":" in nx["text"] or re.search(r"акт\s+освидетельствования", nx["text"], re.I):
                    break
                ls.append(nx)
            sp = Span(ls)
            a = sp.text.index(":") + 1
            name = norm(sp.text[a:])
            if name:
                f["объект"] = span_val(name, sp, a + (len(sp.text[a:]) - len(sp.text[a:].lstrip())), len(sp.text), fi)
            break
    it = _items(L)
    for no, key in (("1", "работы"), ("7", "последующие_работы")):
        if no in it:
            sp = it[no]["span"]
            a = _after(sp, r"(?:работы|работ):\s*") if ":" in sp.text else _after(sp, r"")
            f[key] = (not_filled(no, it[no], fi) if blank(sp.text[a:]) else
                      span_val(norm(sp.text[a:]), sp, a, len(sp.text), fi))
    if "2" in it:
        sp = it["2"]["span"]
        m = re.search(r"шифр\s*:?\s*([^,;:]+),?\s*(лист[ы]?\s*[\d, ]+)?", sp.text)
        if m:
            v = norm(f"{m.group(1)}, {m.group(2)}" if m.group(2) else m.group(1)).strip(" ,")
            f["проект"] = span_val(v, sp, m.start(1), m.end(), fi, kind="номер")
            f["шифр_проекта"] = span_val(norm(m.group(1)).strip(" ,"), sp, m.start(1), m.end(1), fi, kind="номер")
        else:
            f["проект"] = undefined("шифр проекта в п. 2 не найден", it["2"]["lines"][0], fi)
    if "5" in it:
        sp = it["5"]["span"]
        ds = [(".".join(m.groups()), m.start(), m.end()) for m in re.finditer(DATE, sp.text)]
        if len(ds) < 2:
            ds = word_dates(sp.text)
        if len(ds) >= 2:
            f["начало"] = span_val(ds[0][0], sp, ds[0][1], ds[0][2], fi, kind="дата", raw=sp.text[ds[0][1]:ds[0][2]])
            f["окончание"] = span_val(ds[1][0], sp, ds[1][1], ds[1][2], fi, kind="дата", raw=sp.text[ds[1][1]:ds[1][2]])
        else:
            f["начало"] = undefined("даты работ в п. 5 не прочитаны", it["5"]["lines"][0], fi)
    if "4" in it:
        sp = it["4"]["span"]
        a = _after(sp, r"(?:требованиям|работ):\s*")
        f["приложения"] = (not_filled("4", it["4"], fi) if blank(sp.text[a:]) else
                           span_val(norm(sp.text[a:]), sp, a, len(sp.text), fi))
        f["ссылки_ИС"] = [span_val(m.group(1), sp, m.start(), m.end(), fi, kind="номер")
                         for m in re.finditer(r"[Ии]сполнительная\s+схема\s*№\s*([\w\-/.]+)", sp.text)]
    if "3" in it:
        sp = it["3"]["span"]
        a = _after(sp, r"применены:\s*")
        t = sp.text[a:]
        if blank(t):
            f["материалы"] = []
            f["материалы_пункт"] = not_filled("3", it["3"], fi)
        elif re.search(r"не\s+применялись", t, re.I):
            f["материалы"] = []
        else:
            mats = []
            # каждый материал — свой фрагмент текста пункта и СВОИ строки (P1A02)
            for pm in re.finditer(r"[^;]+", t):
                part = pm.group(0)
                if blank(part):
                    continue
                pa = a + pm.start() + (len(part) - len(part.lstrip()))
                part = part.strip()
                pb = pa + len(part)
                m = re.match(r"(?P<name>.+?)\s*[–—-]\s*" + QKIND + r"\s*№\s*(?P<no>.+?),\s*срок\s+действия\s*"
                             + DATE + r"\s*[-–—]\s*" + DATE, part, re.I)
                if m:
                    g = m.groups()

                    def sv(v, grp, kind="текст", raw=None, _m=m, _pa=pa):
                        return span_val(v, sp, _pa + _m.start(grp), _pa + _m.end(grp), fi, kind=kind, raw=raw)
                    name = norm(m.group("name"))
                    mat = {"наименование": sv(name, "name", kind="марка"),
                           "вид_материала": material_kind(name),
                           "вид_документа": sv(norm(g[1]).lower(), 2),
                           "номер_документа": sv(code(m.group("no")), "no", kind="номер", raw=m.group("no")),
                           "срок_с": sv(f"{g[3]}.{g[4]}.{g[5]}", 4, kind="дата"),
                           "срок_по": sv(f"{g[6]}.{g[7]}.{g[8]}", 7, kind="дата"),
                           "фрагмент": span_val(part, sp, pa, pb, fi)}
                    mk = _mark_in(name)
                    if mk:
                        mat["марка"] = span_val(mk[0], sp, pa + m.start("name") + mk[1], pa + m.start("name") + mk[2],
                                                fi, kind="марка")
                    mats.append(mat)
                else:
                    mats.append({"наименование": undefined("материал и документ качества не разобраны: " + part[:80],
                                                           sp.lines_of(pa, pb)[0], fi),
                                 "фрагмент": span_val(part, sp, pa, pb, fi)})
            f["материалы"] = mats
    return f


def _mark_in(name):
    """Марка в наименовании материала: (марка, начало, конец) или None."""
    for rx in (MARK_TAPE, MARK_CABLE):
        m = re.search(rx, name)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).replace("‐", "-").replace("–", "-"), m.start(1), m.end(1)
    return None


def qdoc(doc, fi):
    L = _flat(doc)
    f = {}
    NO = r"^\W*(?:№|N[eo°º2]?|Ne|No)\s*(.+)$"
    REG = r"регистрационный\s+номер(?:\s+(?:декларации|сертификата)[^:]*)?\s*:?\s*(.+)$"
    for i, l in enumerate(L[:20]):      # номер под заголовком (заголовок — за логотипами и названием системы)
        if _heading(l["text"], "сертификатсоответствия") or _heading(l["text"], "декларацияосоответствии") or \
                (i < 6 and re.search(r"(сертификат|декларация)", l["text"].translate(LAT2CYR), re.I)):
            for j in range(i + 1, min(i + 3, len(L))):
                m = re.match(NO, L[j]["text"]) or re.match(r"^\s*" + REG, L[j]["text"], re.I)
                if m and re.search(r"\d", m.group(1)):
                    f["номер"] = val(code(m.group(1)), L[j], fi, raw=m.group(1), kind="номер")
                    break
            break
    if "номер" not in f:                # номер ЕАЭС в верхней строке формы (заголовок на скане не прочитан)
        for l in L[:8]:
            m = re.match(r"^\W*\S{0,3}\W*(?:№|N[eo°º2]?|Ne|No)\s*(.+)$", l["text"])
            if m and re.search(r"\d", m.group(1)) and re.search(r"[A-Za-zА-Яа-я]{2}", m.group(1)) and \
                    re.search(r"\b(ru|ру)\b|еаэс|eas", m.group(1), re.I):
                f["номер"] = val(code(m.group(1)), l, fi, raw=m.group(1), kind="номер")
                break
    if "номер" not in f:                # декларация ЕАЭС: «Регистрационный номер декларации о соответствии: …»
        for l in L:
            m = re.search(r"(?:" + REG + r")|(?:о\s+соответствии\s*:\s*(.+)$)", l["text"], re.I)
            if m:
                v = (m.group(1) or m.group(2) or "").strip()
                if re.search(r"\d", v) and re.search(r"[A-Za-zА-Яа-я]", v):
                    f["номер"] = val(code(v), l, fi, raw=v, kind="номер")
                    break
    for l in L:
        t = re.sub(r"\s*\.\s*", ".", l["text"])
        d = DATE if l["method"] in ("текстовый_слой", "docx") else DATE_OCR
        m = re.search(r"с\s*" + d + r".{0,6}?по\s*" + d, t)
        if m:
            f["срок_с"] = val(".".join(m.groups()[:3]), l, fi, raw=l["text"], kind="дата")
            f["срок_по"] = val(".".join(m.groups()[3:]), l, fi, raw=l["text"], kind="дата")
            break
    for i, l in enumerate(L):
        if re.search(r"продукция", l["text"], re.I):
            ls = [l]
            k = i + 1
            while k < len(L) and not re.match(r"^\W*[А-ЯA-Z]{4,}[ :]", L[k]["text"]) and sum(len(x["text"]) for x in ls) < 400:
                ls.append(L[k])
                k += 1
            sp = Span(ls)
            m0 = re.search(r"продукция\s*:?\s*", sp.text, re.I)
            a = m0.end()
            body = sp.text[a:]
            cut = re.search(r",\s*марок|\.\s*Серийн", body)
            pe = a + (cut.start() if cut else len(body.rstrip(" .")))
            f["продукция"] = span_val(norm(sp.text[a:pe]), sp, a, pe, fi, kind="продукция")
            m = re.search(r"марок\s*:?\s*(.+?)(?:\.\s|\.$|$)", body)
            # «марок нет», прочитанное OCR, так же ненадёжно, как прочитанные марки — тоже с пометкой ВИЗ
            if m:
                lst = m.group(1)
                cut2 = re.search(r"\s+(с\s+числом|сечени|на\s+номинальн|с\s+медн|изготовлен)|;", lst)
                lst = lst[:cut2.start()] if cut2 else lst
                marks = [code(re.split(r"\s+(?=[а-яё])", x.strip())[0]) for x in re.split(r",\s*", lst) if x.strip()]
                marks = [x for x in marks if 2 <= len(x) <= 20 and re.search(r"[А-ЯA-Z]", x)]
                f["марки"] = span_val(marks, sp, a + m.start(1), a + m.start(1) + len(lst), fi, kind="марка")
            else:
                f["марки"] = span_val([], sp, a, pe, fi, kind="марка")
            break
    for l in L:
        m = re.search(r"изготовитель\s*:?\s*(.+)$", l["text"], re.I)
        if m:
            f["изготовитель"] = val(norm(m.group(1)), l, fi)
            break
    for k, why in (("номер", "номер документа не прочитан"), ("срок_с", "срок действия не прочитан"),
                   ("срок_по", "срок действия не прочитан"), ("продукция", "продукция не прочитана")):
        if k not in f:
            line = next((l for l in L if re.search(r"срок|№|продукц", l["text"], re.I)), L[0] if L else None)
            f[k] = undefined(why + " — требуется визуальная сверка", line, fi)
    return f


def _design_values(L, fi):
    """Кабели (марка, длина), ленты, подсыпка — ВСЕ упоминания со страницей и строкой (P1A03)."""
    cables, tapes, sand = [], [], []
    for l in L:
        t = l["text"]
        for m in re.finditer(r"Кабель\s+" + MARK_CABLE + r"(?P<ctx>[^,;]*?)\s*,\s*L\s*=\s*(\d+(?:[.,]\d+)?)\s*м", t):
            cables.append({"марка": val(re.sub(r"\s+", " ", m.group(1)), l, fi, kind="марка"),
                           "длина_м": val(m.group(3).replace(".", ","), l, fi, kind="число"),
                           "контекст": val(norm(t), l, fi)})
        named = [m.start(1) for m in re.finditer(r"Лента\s+сигнальная\s+" + MARK_TAPE, t)]
        for m in re.finditer(r"Лента\s+сигнальная\s+" + MARK_TAPE, t):
            tapes.append({"марка": val(m.group(1).replace(" ", ""), l, fi, kind="марка"), "контекст": val(norm(t), l, fi)})
        # «ЛСЭ-…» — обозначение сигнальной ленты само по себе (на разрезах чертежа без слов «лента сигнальная»)
        for m in re.finditer(r"(?<![\w-])" + MARK_TAPE, t):
            if m.start(1) not in named:
                tapes.append({"марка": val(m.group(1).replace(" ", ""), l, fi, kind="марка"),
                              "контекст": val(norm(t), l, fi)})
        m = re.search(r"толщин[а-я]*\s+(\d+)\s*мм", t)
        if m:
            sand.append({"толщина_мм": val(m.group(1), l, fi, kind="число"), "контекст": val(norm(t), l, fi)})
    return cables, tapes, sand


def _single(items, key, what):
    """Единичное значение — только если все упоминания дают одно значение; иначе неопределённо с вариантами."""
    vals = [x[key] for x in items if x[key].get("value") is not None]
    distinct = sorted({str(v["value"]) for v in vals})
    if not vals:
        return None
    if len(distinct) == 1:
        v = dict(vals[0])
        if len(vals) > 1:
            v["упоминаний"] = len(vals)
        return v
    return {"value": None, "why": f"в документе несколько значений «{what}»: {', '.join(distinct)} — связь с "
                                  f"проверяемой работой не установлена, значение не выбирается",
            "варианты": [{"value": v["value"], "page": v["page"], "quote": v["quote"], "zone": v["zone"]} for v in vals],
            "needs_visual": False}


def scheme(doc, fi):
    L = _flat(doc)
    f = {}
    for l in L:
        m = re.search(r"исполнительная\s+схема\s*№\s*([^\s.,;]+)", l["text"], re.I)
        if m:
            f["номер"] = val(m.group(1), l, fi, kind="номер")
            break
    cables, tapes, _ = _design_values_scheme(L, fi)
    f["кабели"], f["ленты"] = cables, tapes
    return f


def _design_values_scheme(L, fi):
    """В исполнительной схеме кабель записан «Кабель <марка> в траншее, L=85 м» — между маркой и длиной допускается
    пояснение без запятой."""
    return _design_values(L, fi)


def letter(doc, fi):
    """Письмо-согласование: номер, дата и решения по пунктам с ТОЧНОЙ формулировкой. Отрицание «не согласовано»
    распознаётся по словам строки; предмет решения — текст до тире; для замены — «из»/«на» (марки)."""
    f, dec = {}, []
    L = _flat(doc)
    for l in L:
        t = l["text"]
        m = re.search(r"[иu][сc][хx][.,]?\s*(?:№|N[eoеº°2]?)\s*(\S+)\s+[оo]т\s+" + DATE_OCR, t, re.I)
        if m and re.search(r"в\s+ответ\s+на|ваше\s+письмо|на\s+ваш[еи]?\s", t[:m.start()], re.I):
            m = None        # реквизиты письма, на которое дан ответ, — не номер этого письма
        if m and "номер" not in f:
            f["номер"] = val(m.group(1).rstrip(".,;"), l, fi, kind="номер")
            f["дата"] = val(".".join(m.groups()[1:]), l, fi, kind="дата")
    for i, l in enumerate(L):
        t = l["text"]
        # «согласовано / не согласована / согласованы», но не «О согласовании»; отрицание — «не» перед словом
        m = re.search(r"(?:^|[\s—–-])(не\s+)?согласован(?:о|а|ы)?(?![а-яё])", t, re.I)
        if not m:
            continue
        neg = bool(m.group(1))
        cond = bool(re.search(r"при\s+условии|с\s+условием", t, re.I))
        subj = re.split(r"\s[—–-]\s", t)[0] if re.search(r"\s[—–-]\s", t) else t[:m.start()]
        rep = re.search(r"(?:замен[аеуы]\w*)\s+(.+?)\s+на\s+(.+?)(?:\s[—–-]|$)", subj, re.I)
        d = {"решение": "не согласовано" if neg else ("согласовано с условием" if cond else "согласовано"),
             "предмет": norm(subj).strip(" .—–-"), "текст": t}
        if rep:
            d["замена_из"] = _mark_in(rep.group(1))[0] if _mark_in(rep.group(1)) else norm(rep.group(1))
            d["замена_на"] = _mark_in(rep.group(2))[0] if _mark_in(rep.group(2)) else norm(rep.group(2))
            d["вид_материала"] = material_kind(subj)
        dec.append(val(d, l, fi, kind="отрицание"))
    f["решения"] = dec
    return f


def project(doc, fi):
    L = _flat(doc)
    f = {}
    codes = {}
    for l in L:                 # шифр — самое частое обозначение «NN-NN-…» в штампах листов
        for m in re.finditer(CODE, l["text"]):
            codes.setdefault(m.group(0), []).append(l)
    if codes:
        best = max(codes, key=lambda k: len(codes[k]))
        if len(codes) == 1 or len(codes[best]) > max(len(v) for k, v in codes.items() if k != best):
            f["шифр"] = val(best, codes[best][0], fi, kind="номер")
    cables, tapes, sand = _design_values(L, fi)
    f["кабели"], f["ленты"], f["подсыпки"] = cables, tapes, sand
    for key, items, k, what in (("кабель", cables, "марка", "марка кабеля"), ("длина_м", cables, "длина_м", "длина кабеля"),
                                ("лента", tapes, "марка", "марка ленты"), ("подсыпка_мм", sand, "толщина_мм", "толщина подсыпки")):
        v = _single(items, k, what)
        if v is not None:
            f[key] = v
    # длина однозначна только вместе с однозначной маркой кабеля: при нескольких кабелях длина не выбирается
    if "кабель" in f and f["кабель"].get("value") is None and "длина_м" in f and f["длина_м"].get("value") is not None:
        f["длина_м"] = {"value": None, "why": "в проекте несколько кабелей — длина не относится однозначно к "
                                              "проверяемой работе", "варианты": f["кабель"]["варианты"],
                        "needs_visual": False}
    return f


RESOURCE_ROW = r"^(от|ом|эм|м|отм|от\s*\(зт\)|отм\s*\(зтм\)|зт|зтм|фот|нр|сп)\b"


def _col(coord):
    return re.match(r"[A-Z]+", str(coord)).group(0)


def _number(x):
    try:
        float(str(x).replace(",", ".").replace(" ", ""))
        return True
    except ValueError:
        return False


def _norm_basis(s):
    """Обоснование позиции — код сметного норматива или цены: буквы и цифры с разделителями (ГЭСН01-01-013-01,
    ФСБЦ-01.7.06.08-0012, ТЦ_59.1.21.01_…, ФЕРм08-02-…) или цифровой код из нескольких групп (02-15-1-01-0063).
    Номер графы («2»), обозначение ресурса («ОТ(ЗТ)», «ЭМ», «М») и единица измерения кодом не являются."""
    s = str(s or "").strip()
    if not s or _number(s) or re.match(RESOURCE_ROW, s.casefold()):
        return False
    if re.search(r"[A-Za-zА-Яа-я]", s):
        return bool(re.search(r"\d", s) and re.search(r"[-_./]", s))
    return len(re.findall(r"\d+", s)) >= 3 and bool(re.fullmatch(r"[\d\-./_ ]+", s))


HEAD = (("номер", r"^\s*№\s*(п\s*/?\s*п|поз)"), ("обоснование", r"обоснован|^\s*шифр|^\s*код\s+(норм|расц)"),
        ("наименование", r"наименован"), ("ед", r"^\s*ед(\.|иниц)"), ("количество", r"^\s*кол(\.|-?\s*во|ичеств)"))


def _header(lines):
    """Графы таблицы сметы по строке заголовка: {поле: буква графы} (номер, обоснование, наименование, единица,
    количество) или None, если заголовок не найден."""
    for _, l in lines:
        cols = {}
        for k, v in l["cells"]:
            for key, rx in HEAD:
                if key not in cols and re.search(rx, str(v), re.I):
                    cols[key] = _col(k)
                    break
        if {"номер", "обоснование", "наименование", "количество"} <= set(cols):
            return cols
    return None


def estimate(doc, fi):
    """Позиции локального сметного расчёта по СТРУКТУРЕ строки (P1-MVP.4, реальная ЛСР):
    позиция — целый номер в графе «№ п/п», код норматива или цены в графе «Обоснование», наименование и числовое
    количество (единица может отсутствовать). Графы берутся по строке заголовка таблицы; без заголовка — по порядку
    заполненных ячеек. Не позиции: строка номеров граф «1 | 2 | 3 …», строки ресурсов («1 | ОТ(ЗТ)», «2 | ЭМ», «4 | М»,
    коды ресурсов в графе «Обоснование» без номера в графе «№ п/п»), «Итого», «Всего по позиции», НР и СП.
    Совпадающие номера позиций не объединяются и не удаляются — каждая позиция сохраняется со своей строкой.
    -> {"позиции": [...], "отброшено": {причина: число}, "графы": {...} | None}."""
    lines = [(p, l) for p in doc["pages"] for l in p["lines"] if l.get("cells")]
    head = _header(lines)
    skipped = {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    rows = []
    for p, l in lines:
        cells = l["cells"]
        if head:
            bycol = {_col(k): (k, v) for k, v in cells}
            row = int(re.search(r"\d+", cells[0][0]).group(0))
            get = {key: bycol.get(head[key]) if head.get(key) else None for key, _ in HEAD}
            if not get["номер"]:
                continue
            vals = {key: (str(x[1]).strip() if x else "") for key, x in get.items()}
            coords = [x[0] if x else f"{head.get(key, '?')}{row}" for key, x in get.items()]
        else:
            if len(cells) < 5:
                continue
            vals = dict(zip(("номер", "обоснование", "наименование", "ед", "количество"),
                            (str(v).strip() for _, v in cells[:5])))
            coords = [k for k, _ in cells[:5]]
        if not re.fullmatch(r"\d+", vals["номер"]):
            continue
        if all(_number(v) for v in (vals["обоснование"], vals["наименование"], vals["количество"]) if v):
            skip("строка номеров граф")
            continue
        if not _norm_basis(vals["обоснование"]):
            skip("строка ресурса или без кода норматива")
            continue
        if not (re.search(r"[A-Za-zА-Яа-я]{3}", vals["наименование"]) and _number(vals["количество"])
                and not (vals["ед"] and _number(vals["ед"]))):
            skip("нет наименования или количества")
            continue
        rows.append((p, l, vals, coords))
    if not head and rows:          # без заголовка: номер позиции — в самой частой графе номеров
        cols = [_col(l["cells"][0][0]) for _, l, _, _ in rows]
        nc = max(set(cols), key=cols.count)
        keep = [r for r in rows if _col(r[1]["cells"][0][0]) == nc]
        for _ in range(len(rows) - len(keep)):
            skip("номер не в графе «№ п/п» (строка ресурса)")
        rows = keep
    pos = []
    for p, l, v, coords in rows:
        pos.append({"номер": v["номер"], "обоснование": v["обоснование"], "наименование": v["наименование"],
                    "ед": v["ед"], "количество": v["количество"].replace(".", ","), "zone": l["zone"], "page": p["page"],
                    "ячейки": coords, "quote": l["text"], "idx": l.get("idx"),
                    "method": "xlsx", "confidence": 0.99, "needs_visual": False,
                    "файл": fi["файл"], "sha256": fi["sha256"]})
    return {"позиции": pos, "отброшено": skipped, "графы": head}


EXTRACT = {"АОСР": aosr, "сертификат": qdoc, "декларация": qdoc, "исполнительная схема": scheme, "письмо": letter,
           "РД": project, "смета": estimate}
