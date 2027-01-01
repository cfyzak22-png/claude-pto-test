"""P1-MVP.3: рецензирование — отметки и комментарии в КОПИЯХ проверяемых документов.

Источник отметок — пункты заключения (report.build_groups) и места значений, установленные конвейером
(result["места"]: файл, страница, строка/абзац/ячейка, смещение, рамка символов текстового слоя или слов OCR).
Оригиналы не изменяются: копии пишутся в «Документы с замечаниями» с суффиксом «_замечания».

  PDF  — стандартная аннотация Highlight с комментарием (/Contents), ИНКРЕМЕНТАЛЬНОЕ дополнение файла: байты
         оригинала сохраняются как начало копии (проверяется); подписанный PDF с запретом изменений (DocMDP P=1)
         не изменяется, иные подписанные — с предупреждением о подписи. Место на скане перед отметкой
         подтверждается повторным OCR рамки; текстовый слой — текстом внутри рамки.
  DOCX — выделение фрагмента и встроенный комментарий Word (python-docx); текст документа после сохранения
         сверяется с оригиналом; затрагиваются только прогоны с выделяемым фрагментом.
  XLSX — заливка ячейки и примечание; все значения и формулы всех листов сверяются с оригиналом; файлы с рисунками,
         диаграммами, сводными таблицами или макросами не изменяются (openpyxl может их потерять).
  DWG и прочее — не изменяются; ограничение сообщается.
Место не установлено точно (несколько совпадений, нет рамки, повторное чтение не подтвердило) — отметка НЕ
ставится, вопрос остаётся в перечне «не размещено» для инженера. Цвета: подтверждено — красный, требует уточнения —
жёлтый, не проверено — серый, внутренний вопрос (не замечание подрядчику) — голубой."""
import copy, difflib, hashlib, re, shutil, zipfile
from pathlib import Path

from .report import ST_CONFIRMED, ST_CLARIFY, ST_INTERNAL, STATUS_LINE, short, ids_text

DIR_NAME = "Документы с замечаниями"
SUFFIX = "_замечания"
# нейтральное обозначение рецензента во всех копиях (PDF /T, автор комментариев Word и примечаний Excel); без
# названий программы, моделей ИИ и без приписывания результата конкретному человеку
AUTHOR = "Рецензия ИД"
INITIALS = "РИД"
ST_UNVERIFIED = "Не проверено"
ST_COMPARE = "Для сравнения"
COLOR = {ST_CONFIRMED: ("ff3b3b", "RED", "FFFF7B7B"), ST_CLARIFY: ("ffd400", "YELLOW", "FFFFE45C"),
         ST_UNVERIFIED: ("b0b0b0", "GRAY_25", "FFD0D0D0"), ST_INTERNAL: ("8cc4ff", "TURQUOISE", "FFBFDFFF"),
         ST_COMPARE: ("9be09b", "BRIGHT_GREEN", "FFC6EFC6")}
STATUS_TEXT = {**STATUS_LINE, ST_UNVERIFIED: "Не проверено автоматически — нужна сверка с оригиналом.",
               ST_COMPARE: "Значение для сравнения — само по себе НЕ является ошибкой."}
LAT2CYR = str.maketrans("abcehkmoptxyABCEHKMOPTXY", "авсенкмортхуАВСЕНКМОРТХУ")
# Роли значений сигнала (RV02): «fix» — значение, которое нужно исправить или уточнить (цвет статуса пункта);
# «compare» — источник для сравнения, правильное значение или второе обстоятельство (нейтральная отметка «не ошибка»);
# None — не отмечается (контекст, номера актов при сигнале о порядке и т. п.).
ROLE_KIND = {
    "XD_AOSR_DATE_END": {"date": "fix", "end": "compare"},
    "XD_AOSR_ORDER": {"b_date": "fix", "a_date": "compare", "a_no": None, "b_no": None},
    "XD_MARK_RD": {"id_mark": "fix", "rd_mark": "compare"},
    "XD_QD_REF": {"mat_no": "fix", "qd_no": "fix", "mat_name": None, "qd_product": None},
    "XD_QD_VALIDITY": {"valid_to": "fix", "start": "compare"},
    "XD_EST_RD_QTY": {"est_qty": "fix", "rd_qty": "compare", "est_name": None},
    "XD_QD_COVER": {"qd_no": "fix", "mark": "compare"},
    "XD_PROJECT_CODE": {"aosr_code": "fix", "rd_code": "compare"},
    "XD_IS_REF": {"ref": "fix"},
    # К3: обе записи одного акта — «уточнить» (какая верна, не установлено; зелёным «не ошибка» не показывается)
    "XD_WORK_MAT": {"work": "fix", "mat": "fix"},
}


def role_kind(rule, role):
    """Неизвестная роль известного правила — не отмечается (без основания значение ошибочным не показывается)."""
    return ROLE_KIND.get(rule, {}).get(role, None)


def _zip(path):
    """Содержимое ZIP (DOCX/XLSX) в память; файл закрывается сразу — на Windows открытый ZIP блокирует файл."""
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _n(s):
    return re.sub(r"\s+", "", str(s or "")).translate(LAT2CYR).casefold()


# ---- что отмечать ----

def _src_txt(o):
    pg = "" if o["файл"].lower().endswith((".xlsx", ".docx")) else f", стр. {o['стр_файла']}"
    return f"{short(o['документ'])} ({Path(o['файл']).name}{pg}): «{o['значение']}»"


def _counterparts(issue, s):
    """С чем не совпадает: другие ключевые значения того же сигнала — документ, файл, страница, значение."""
    out = []
    for o in issue["источники"]:
        if o is s or (o["документ"] == s["документ"] and o["поле"] == s["поле"]):
            continue
        if role_kind(issue["правило"], o.get("роль_код")) is None:
            continue
        t = _src_txt(o)
        if t not in out:
            out.append(t)
    return out


def _comment(n, ids, status, what, against, todo, against_label="С чем не совпадает"):
    head = f"Пункт № {n} заключения — {STATUS_TEXT[status]}" if n not in (None, "—") else STATUS_TEXT[status]
    lines = [head, f"Что не так: {what}" if status != ST_COMPARE else f"К пункту: {what}"]
    if against:
        lines.append(f"{against_label}: " + "; ".join(against))
    lines += [f"Что сделать: {todo}", f"ID в реестре: {ids}"]
    return "\n".join(lines)


def plan(result, issues, groups):
    """Отметки по пунктам заключения. Цвет статуса — только у значения, которое нужно исправить или уточнить;
    источники сравнения — нейтральная отметка «не ошибка»; одна отметка на место (у места — «fix» важнее)."""
    places = result.get("места") or {}
    by_id = {i["ID"]: i for i in issues}
    marks, seen = [], {}
    for g in groups:
        st = g["статус"]
        members = [by_id[x] for x in g["ID"] if x in by_id]
        for i in members:
            items = [(s, role_kind(i["правило"], s.get("роль_код"))) for s in i["источники"]]
            items += [(c, "compare") for c in i["контекст"] if c["поле"].endswith(".решение")]
            for s, kind in items:
                if kind is None:
                    continue
                key = (g["№"], s["документ"], s["поле"])
                prev = seen.get(key)
                if prev is not None and (prev["вид"] == "fix" or kind == "compare"):
                    continue
                pl = places.get(f"{s['документ']}|{s['поле']}")
                if kind == "fix":
                    status, what, against = st, g["суть"], _counterparts(i, s)
                    lbl = "С чем не совпадает"
                else:
                    status = ST_COMPARE
                    if s.get("роль_код") == "контекст":
                        what = (f"решение по замене в этом письме: «{s['значение']}»"
                                + (" (прочитано со скана — сверить формулировку). " if s["требует_сверки"] else ". ")
                                + g["суть"])
                    else:
                        what = g["суть"]
                    against = [_src_txt(o) for o in i["источники"]
                               if role_kind(i["правило"], o.get("роль_код")) == "fix"]
                    lbl = "Сравнивается с"
                m = {"пункт": g["№"], "ID": ids_text(g), "статус": status, "вид": kind, "документ": s["документ"],
                     "поле": s["поле"], "значение": s["значение"], "файл": s["файл"], "место": pl,
                     "комментарий": _comment(g["№"], ids_text(g), status, what, against, g["что_сделать"], lbl)}
                if prev is not None:
                    marks.remove(prev)
                seen[key] = m
                marks.append(m)
    # одно и то же место в разных пунктах: исправляемое важнее «для сравнения»
    fixed = {(m["документ"], m["поле"]) for m in marks if m["вид"] == "fix"}
    marks = [m for m in marks if m["вид"] == "fix" or (m["документ"], m["поле"]) not in fixed]
    # непроверенные места (журнал «не проверено»): номер документа качества на скане — серым
    for x in result.get("журнал_проверок", []):
        if x["итог"] != "не проверено" or x["проверка"] != "XD_QD_REF" or len(x["документы"]) != 2:
            continue
        qd = x["документы"][1]
        pl = places.get(f"{qd}|номер")
        if not pl:
            continue
        marks.append({"пункт": None, "ID": "—", "статус": ST_UNVERIFIED, "вид": "fix", "документ": qd, "поле": "номер",
                      "значение": pl["значение"], "файл": pl["файл"], "место": pl,
                      "комментарий": _comment(None, "—", ST_UNVERIFIED,
                                              f"номер документа прочитан со скана неоднозначно: «{pl['значение']}»; "
                                              f"ссылка — {short(x['документы'][0])}",
                                              [], "Визуально сверить номер по оригиналу; не считать документ "
                                                  "отсутствующим до сверки.")})
    return marks


# ---- PDF ----

def _pdf_signed(reader):
    """-> (подписан, изменения_запрещены)."""
    root = reader.trailer["/Root"]
    perms = root.get("/Perms")
    locked = False
    if perms is not None:
        dm = perms.get_object().get("/DocMDP")
        if dm is not None:
            for ref in dm.get_object().get("/Reference", []):
                tp = ref.get_object().get("/TransformParams")
                if tp is not None and int(tp.get_object().get("/P", 2)) == 1:
                    locked = True
    af = root.get("/AcroForm")
    signed = False
    if af is not None:
        af = af.get_object()
        if int(af.get("/SigFlags", 0)) & 1:
            signed = True
        for f in af.get("/Fields", []):
            fo = f.get_object()
            if fo.get("/FT") == "/Sig" and fo.get("/V") is not None:
                signed = True
    return signed or locked, locked


def _verify_pdf_place(src, pl, cache):
    """Подтверждение места перед отметкой: текстовый слой — текст внутри рамки совпадает со значением; скан —
    повторное OCR рамки совпадает со значением (с учётом начертания)."""
    import pdfplumber
    from . import pages as PG
    b = pl.get("рамка")
    if not b:
        return False, pl.get("причина") or "точная рамка значения не установлена"
    if pl.get("метод") == "текстовый_слой":
        with pdfplumber.open(str(src)) as pdf:
            pg = pdf.pages[pl["страница"] - 1]
            got = pg.within_bbox((b[0] - 0.6, b[1] - 0.6, b[2] + 0.6, b[3] + 0.6)).extract_text() or ""
        ok = _n(got) == _n(pl["значение"])
        return ok, "" if ok else f"текст в рамке «{got}» не совпал со значением"
    if pl.get("метод") == "ocr":
        key = (str(src), pl["страница"], tuple(b))
        if key not in cache:
            cache[key] = PG.ocr_crops(src, {pl["страница"]: [("x", b)]}).get("x", "")
        got = cache[key]
        r = difflib.SequenceMatcher(None, _n(got), _n(pl["значение"])).ratio()
        ok = r >= 0.8
        return ok, "" if ok else f"повторное OCR рамки дало «{got}» — координаты не подтверждены"
    return False, "метод чтения не позволяет установить место на странице"


def review_pdf(src, dst, marks, cache):
    from pypdf import PdfReader, PdfWriter
    from pypdf.annotations import Highlight
    from pypdf.generic import ArrayObject, FloatObject, NameObject, TextStringObject
    reader = PdfReader(str(src))
    signed, locked = _pdf_signed(reader)
    warn = []
    if locked:
        for m in marks:
            m.update(размещено=False, причина="подписанный PDF запрещает изменения (DocMDP) — файл не изменён")
        return False, ["подписанный PDF с запретом изменений — копия не создавалась"]
    if signed:
        warn.append("PDF содержит электронную подпись: отметки добавлены инкрементально (подписанная часть не "
                    "изменена), но отображение статуса подписи в программах просмотра может измениться")
    writer = PdfWriter(str(src), incremental=True)
    placed = 0
    done = set()
    for m in marks:
        pl = m["место"] or {}
        ok, why = _verify_pdf_place(src, pl, cache) if pl else (False, "место значения не установлено")
        page = reader.pages[pl["страница"] - 1] if ok else None
        if ok and int(page.get("/Rotate", 0) or 0) % 360:
            ok, why = False, "страница повёрнута — отметка не ставится без проверки поворота"
        if not ok:
            m.update(размещено=False, причина=why)
            continue
        k = (pl["страница"], tuple(pl["рамка"]))
        if k in done:   # одно место — одна отметка (комментарии объединены ниже при совпадении)
            m.update(размещено=True, причина="", объединено=True)
            continue
        same = [x for x in marks if x is not m and (x.get("место") or {}).get("страница") == pl["страница"]
                and tuple((x.get("место") or {}).get("рамка") or ()) == tuple(pl["рамка"])]
        text = m["комментарий"] + "".join("\n\n" + x["комментарий"] for x in same)
        mb = page.mediabox
        x0, top, x1, bot = pl["рамка"]
        X0, X1 = float(mb.left) + x0 - 0.8, float(mb.left) + x1 + 0.8
        Y1, Y0 = float(mb.top) - top + 0.8, float(mb.top) - bot - 0.8
        h = Highlight(rect=(X0, Y0, X1, Y1), quad_points=ArrayObject([FloatObject(v) for v in
                                                                       (X0, Y1, X1, Y1, X0, Y0, X1, Y0)]),
                      highlight_color=COLOR[m["статус"]][0], printing=True)
        h[NameObject("/Contents")] = TextStringObject(text)
        h[NameObject("/T")] = TextStringObject(AUTHOR)
        h[NameObject("/Subj")] = TextStringObject(f"Пункт № {m['пункт']}" if m["пункт"] else "Не проверено")
        writer.add_annotation(page_number=pl["страница"] - 1, annotation=h)
        done.add(k)
        placed += 1
        m.update(размещено=True, причина="", рамка_pdf=[round(v, 2) for v in (X0, Y0, X1, Y1)], страница=pl["страница"])
    if not placed:
        return False, warn
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as f:
        writer.write(f)
    _close_xref_stream(src, dst)
    return True, warn


def _close_xref_stream(src, dst):
    """P1-MVP.4 (реальный пилот № 1): у PDF с потоком перекрёстных ссылок (линеаризованные сканы) pypdf 5.1 дописывает
    новый поток XRef без «endobj» — такой файл не открывают pdfminer и часть программ просмотра. Исправляется только
    дописанная часть (байты оригинала не затрагиваются; смещения объектов не меняются — вставка после потока)."""
    import re
    n0 = Path(src).stat().st_size
    b = Path(dst).read_bytes()
    tail = b[n0:]
    fixed = re.sub(rb"(endstream\s*)(startxref)", rb"\1endobj\n\2", tail)
    if fixed != tail:
        Path(dst).write_bytes(b[:n0] + fixed)


def check_pdf(src, dst):
    """Копия = байты оригинала + дополнение; число страниц и текст страниц совпадают."""
    import pdfplumber
    a, b = Path(src).read_bytes(), Path(dst).read_bytes()
    if not b.startswith(a):
        return False, "начало копии не совпадает с оригиналом"
    with pdfplumber.open(str(src)) as p1, pdfplumber.open(str(dst)) as p2:
        if len(p1.pages) != len(p2.pages):
            return False, "число страниц изменилось"
        for x, y in zip(p1.pages, p2.pages):
            if (x.extract_text() or "") != (y.extract_text() or ""):
                return False, f"текст страницы {x.page_number} изменился"
    return True, "байты оригинала сохранены, страницы и текст совпадают"


# ---- DOCX ----

def _docx_texts(d):
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    return ["".join(t.text or "" for t in el.iter(W + "t")) for el in d.element.body.iter(W + "p")]


def _docx_para(d, zone):
    import docx
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    m = re.fullmatch(r"абзац (\d+)", zone or "")
    if m:
        ps = [el for el in d.element.body.iterchildren() if el.tag == W + "p"]
        k = int(m.group(1)) - 1
        return docx.text.paragraph.Paragraph(ps[k], d) if 0 <= k < len(ps) else None
    m = re.fullmatch(r"таблица (\d+), строка (\d+), столбец (\d+)(?:–\d+)?", zone or "")
    if m:
        ts = [el for el in d.element.body.iterchildren() if el.tag == W + "tbl"]
        t, r, c = (int(x) - 1 for x in m.groups())
        if t < len(ts):
            tbl = docx.table.Table(ts[t], d)
            try:
                cell = tbl.cell(r, c)
            except IndexError:
                return None
            ps = [p for p in cell.paragraphs if p.text.strip()]
            return ps[0] if len(ps) == 1 else None
    return None


def _split_runs(p, a, b):
    """Прогоны абзаца, точно покрывающие символы [a, b) сырого текста (прогоны на границах делятся копией XML).
    -> список прогонов или None."""
    runs = list(p.runs)
    if "".join(r.text for r in runs) != p.text:
        return None   # в абзаце есть текст вне прогонов (поля, гиперссылки) — безопасно не выделить
    pos, out = 0, []
    for r in runs:
        t = r.text
        s, e = pos, pos + len(t)
        pos = e
        if e <= a or s >= b:
            continue
        cut_l, cut_r = max(a - s, 0), min(b - s, len(t))
        el = r._r
        if cut_r < len(t):   # правая часть — в новый прогон после текущего
            tail = copy.deepcopy(el)
            el.addnext(tail)
            r.text, tail_run = t[:cut_r], type(r)(tail, r._parent)
            tail_run.text = t[cut_r:]
            t = t[:cut_r]
        if cut_l > 0:        # левая часть остаётся в текущем, выделяемая — в новом
            mid = copy.deepcopy(el)
            el.addnext(mid)
            r.text = t[:cut_l]
            r = type(r)(mid, r._parent)
            r.text = t[cut_l:]
        out.append(r)
    return out or None


def _norm_map(raw):
    """Отображение позиции нормализованного текста («пробелы сжаты, края обрезаны» — как в читателе) на позицию
    сырого текста абзаца."""
    idx, out, prev_sp = [], [], True
    for i, ch in enumerate(raw):
        if ch.isspace():
            if not prev_sp:
                out.append(" ")
                idx.append(i)
            prev_sp = True
        else:
            out.append(ch)
            idx.append(i)
            prev_sp = False
    while out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def review_docx(src, dst, marks):
    import docx
    from docx.enum.text import WD_COLOR_INDEX
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    d = docx.Document(str(dst))
    before = _docx_texts(docx.Document(str(src)))
    placed = 0
    for m in marks:
        pl = m["место"] or {}
        p = _docx_para(d, pl.get("зона_строки")) if pl.get("точно") else None
        if p is None:
            m.update(размещено=False, причина=pl.get("причина") or "абзац или ячейка значения не определены однозначно")
            continue
        norm, idx = _norm_map(p.text)
        st = pl.get("смещение")
        if norm != pl.get("строка") or st is None or norm[st:st + len(m["значение"])] != m["значение"]:
            m.update(размещено=False, причина="текст абзаца не совпал с прочитанным — место не подтверждено")
            continue
        a, b = idx[st], idx[st + len(m["значение"]) - 1] + 1
        runs = _split_runs(p, a, b)
        if not runs:
            m.update(размещено=False, причина="фрагмент не выделяется безопасно (текст вне прогонов)")
            continue
        for r in runs:
            r.font.highlight_color = getattr(WD_COLOR_INDEX, COLOR[m["статус"]][1])
        d.add_comment(runs, text=m["комментарий"], author=AUTHOR, initials=INITIALS)
        placed += 1
        m.update(размещено=True, причина="")
    if not placed:
        dst.unlink()
        return False, []
    d.save(str(dst))
    after = _docx_texts(docx.Document(str(dst)))
    if after != before:
        dst.unlink()
        for m in marks:
            m.update(размещено=False, причина="после добавления комментариев текст документа изменился — копия удалена")
        return False, ["текст копии не совпал с оригиналом — копия не сохранена"]
    return True, []


def check_docx(src, dst):
    import docx
    a, b = docx.Document(str(src)), docx.Document(str(dst))
    if _docx_texts(a) != _docx_texts(b):
        return False, "текст абзацев изменился"
    if docx_structure(src) != docx_structure(dst):
        return False, "структура документа (таблицы, рисунки, разделы) изменилась"
    za, zb = _zip(src), _zip(dst)
    ma = sorted(n for n in za if n.startswith("word/media/"))
    mb = sorted(n for n in zb if n.startswith("word/media/"))
    if ma != mb or any(za[n] != zb[n] for n in ma):
        return False, "изображения документа изменились"
    return True, "текст абзацев и таблиц, изображения совпадают"


# ---- XLSX ----

UNSAFE_XLSX = ("xl/drawings/", "xl/charts/", "xl/media/", "xl/pivotTables/", "xl/pivotCache/", "xl/vbaProject.bin",
               "xl/slicers/", "xl/externalLinks/", "xl/queryTables/", "xl/connections.xml", "xl/embeddings/",
               "xl/ctrlProps/", "xl/timelines/", "customXml/")
X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
XR = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def xlsx_snapshot(path):
    """Содержимое книги на уровне XML (не через openpyxl): листы по порядку, у каждой ячейки — тип, формула и
    СОХРАНЁННОЕ значение (строки через общую таблицу строк), объединения, проверки данных, условное форматирование,
    гиперссылки; заданные имена. Сравнение снимков — проверка сохранности содержимого (RV01)."""
    import xml.etree.ElementTree as ET
    z = _zip(path)
    names = set(z)
    sst = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z["xl/sharedStrings.xml"]).iter(X + "si"):
            sst.append("".join(t.text or "" for t in si.iter(X + "t")))
    wb = ET.fromstring(z["xl/workbook.xml"])
    rels = ET.fromstring(z["xl/_rels/workbook.xml.rels"])
    target = {r.get("Id"): r.get("Target") for r in rels}
    snap = {"листы": [], "имена": sorted((d.get("name"), d.text) for d in wb.iter(X + "definedName"))}
    for sh in wb.iter(X + "sheet"):
        t = target[sh.get(XR + "id")].lstrip("/")
        t = t if t.startswith("xl/") else "xl/" + t
        root = ET.fromstring(z[t])
        cells = {}
        for c in root.iter(X + "c"):
            typ, f, v = c.get("t") or "n", c.findtext(X + "f"), c.findtext(X + "v")
            if typ == "s" and v is not None:
                v, typ = sst[int(v)], "str"
            elif typ == "inlineStr":
                v, typ = "".join(x.text or "" for x in c.iter(X + "t")), "str"
            elif typ == "str":
                typ = "str"
            if f is None and v in (None, ""):
                continue
            cells[c.get("r")] = (typ, f, v)
        snap["листы"].append({"имя": sh.get("name"), "ячейки": cells,
                              "объединения": sorted(m.get("ref") for m in root.iter(X + "mergeCell")),
                              "проверки_данных": len(list(root.iter(X + "dataValidation"))),
                              "условное_форматирование": len(list(root.iter(X + "conditionalFormatting"))),
                              "гиперссылки": len(list(root.iter(X + "hyperlink")))})
    return snap


def _has_formulas(path):
    z = _zip(path)
    rx = re.compile(rb"<(?:[A-Za-z_][\w.-]*:)?f[\s>/]")   # <f>, <x:f>, <ns0:f …> — любой префикс
    return any(rx.search(z[n]) for n in z if n.startswith("xl/worksheets/") and n.endswith(".xml"))


def _xlsx_cell(ws, pl, value):
    m = re.match(r"лист «(.+)», строка (\d+)$", pl.get("зона_строки") or "")
    if not m or m.group(1) != ws.title:
        return None
    row = int(m.group(2))
    hits = []
    for c in ws[row]:
        v = c.value
        if v is None:
            continue
        if str(v) == value or (isinstance(v, (int, float)) and _num(value) == float(v)):
            hits.append(c)
    return hits[0] if len(hits) == 1 else None


def _num(s):
    try:
        return float(str(s).replace(",", "."))
    except ValueError:
        return None


def review_xlsx(src, dst, marks):
    """Примечания и заливка ячеек. Книга НЕ изменяется (берётся побайтная копия, замечания — в реестр), если в ней
    есть формулы (openpyxl теряет сохранённые результаты формул — RV01) или значимые объекты, которые openpyxl может
    потерять (рисунки, диаграммы, сводные таблицы, внешние связи, макросы и т. п.)."""
    import openpyxl
    from openpyxl.comments import Comment
    from openpyxl.styles import PatternFill
    names = list(_zip(src))
    bad = sorted({n.split("/")[1] if n.startswith("xl/") else n.split("/")[0] for n in names if n.startswith(UNSAFE_XLSX)})
    why = None
    if bad:
        why = ("книга содержит рисунки, диаграммы, сводные таблицы, связи или макросы (" + ", ".join(bad) +
               ") — безопасно добавить примечания нельзя; передана неизменённая копия, замечание — в реестре")
    elif _has_formulas(src):
        why = ("книга содержит формулы: при добавлении примечаний может потеряться сохранённый результат формул — "
               "передана неизменённая копия, замечание — в реестре")
    if why:
        for m in marks:
            m.update(размещено=False, причина=why)
        return False, [why]
    wb = openpyxl.load_workbook(str(src), data_only=False)
    props = (wb.properties.creator, wb.properties.lastModifiedBy)
    placed = 0
    for m in marks:
        pl = m["место"] or {}
        sm = re.match(r"лист «(.+)», строка \d+$", pl.get("зона_строки") or "")
        ws = wb[sm.group(1)] if sm and sm.group(1) in wb.sheetnames else None
        cell = _xlsx_cell(ws, pl, m["значение"]) if ws is not None else None
        if cell is None:
            m.update(размещено=False, причина="ячейка значения не определена однозначно")
            continue
        cell.fill = PatternFill("solid", fgColor=COLOR[m["статус"]][2])
        text = m["комментарий"] if not cell.comment else cell.comment.text + "\n\n" + m["комментарий"]
        cm = Comment(text, AUTHOR)
        cm.width, cm.height = 420, 260
        cell.comment = cm
        placed += 1
        m.update(размещено=True, причина="", ячейка=f"{ws.title}!{cell.coordinate}")
    if not placed:
        return False, []
    wb.properties.creator, wb.properties.lastModifiedBy = props
    dst.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dst))
    restore_props(src, dst)   # свойства книги — побайтно как в оригинале (openpyxl вписывает своё название)
    ok, why = check_xlsx(src, dst)
    if not ok:
        dst.unlink()
        for m in marks:
            m.update(размещено=False, причина=f"проверка копии не пройдена ({why}) — передана неизменённая копия")
        return False, [why]
    return True, []


def restore_props(src, dst):
    """Части свойств документа (docProps/*) копии заменяются побайтно частями оригинала: библиотека записи не должна
    оставлять в копии своё название, дату или автора. Части, которых не было в оригинале, удаляются из копии только
    если на них нет ссылок (иначе остаются как есть)."""
    a, b = _zip(src), _zip(dst)
    out = dict(b)
    for n in [n for n in b if n.startswith("docProps/")]:
        if n in a:
            out[n] = a[n]
    tmp = Path(str(dst) + ".tmp")
    with zipfile.ZipFile(dst) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for info in zi.infolist():
            zo.writestr(info, out[info.filename])
    tmp.replace(dst)


def check_xlsx(src, dst):
    a, b = xlsx_snapshot(src), xlsx_snapshot(dst)
    if a == b:
        return True, "листы, значения, формулы и их сохранённые результаты, имена, объединения совпадают"
    for k in ("имена",):
        if a[k] != b[k]:
            return False, "заданные имена изменились"
    if [s["имя"] for s in a["листы"]] != [s["имя"] for s in b["листы"]]:
        return False, "состав или порядок листов изменился"
    for x, y in zip(a["листы"], b["листы"]):
        for addr in sorted(set(x["ячейки"]) | set(y["ячейки"])):
            if x["ячейки"].get(addr) != y["ячейки"].get(addr):
                ca, cb = x["ячейки"].get(addr), y["ячейки"].get(addr)
                what = ("потерян сохранённый результат формулы" if ca and cb and ca[1] and ca[1] == cb[1]
                        else "изменилось значение или формула")
                return False, f"лист «{x['имя']}», ячейка {addr}: {what} ({ca} → {cb})"
        for k in ("объединения", "проверки_данных", "условное_форматирование", "гиперссылки"):
            if x[k] != y[k]:
                return False, f"лист «{x['имя']}»: изменилось — {k}"
    return False, "содержимое книги изменилось"


# ---- контроль полноты комплекта ----

def pdf_pages(path):
    from pypdf import PdfReader
    return len(PdfReader(str(path)).pages)


def docx_structure(path):
    """Структура DOCX: тексты всех абзацев (вкл. таблицы), число таблиц, рисунков, разделов, изображения (SHA)."""
    import docx
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    d = docx.Document(str(path))
    body = d.element.body
    z = _zip(path)
    media = {n: hashlib.sha256(z[n]).hexdigest() for n in z if n.startswith("word/media/")}
    return {"абзацы": _docx_texts(d), "таблиц": len(list(body.iter(W + "tbl"))),
            "рисунков": sum(1 for x in body.iter() if isinstance(x.tag, str) and x.tag.endswith("}drawing")),
            "разделов": len(list(body.iter(W + "sectPr"))), "изображения": sorted(media.values())}


def inventory_check(obj_root, out_dir, files):
    """Сверка входной и выходной описи: число файлов, соответствие путей, страницы PDF, структура DOCX, содержимое
    XLSX; у нерецензированных — одинаковый SHA-256. -> (готово, [ошибки], сводка)."""
    obj_root, out_dir = Path(obj_root), Path(out_dir)
    errs = []
    inp = sorted(p.relative_to(obj_root).as_posix() for p in obj_root.rglob("*") if p.is_file())
    out = sorted(p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file())
    mapped = {f["исходный"]: f["копия_в_комплекте"] for f in files}
    if sorted(mapped) != inp:
        errs.append(f"в описи результата не все исходные файлы: {sorted(set(inp) - set(mapped))}")
    if sorted(mapped.values()) != out:
        errs.append(f"лишние или недостающие файлы в папке результата: "
                    f"{sorted(set(out) ^ set(mapped.values()))}")
    for f in files:
        src, dst = obj_root / f["исходный"], out_dir / f["копия_в_комплекте"]
        if not dst.is_file():
            errs.append(f"нет копии: {f['исходный']}")
            continue
        if not f["рецензирован"]:
            if sha(dst) != f["sha256_оригинала"]:
                errs.append(f"копия без отметок отличается от оригинала: {f['исходный']}")
            continue
        ext = src.suffix.lower()
        try:
            if ext == ".pdf" and pdf_pages(src) != pdf_pages(dst):
                errs.append(f"число страниц PDF изменилось: {f['исходный']}")
            elif ext == ".docx" and docx_structure(src) != docx_structure(dst):
                errs.append(f"структура DOCX изменилась: {f['исходный']}")
            elif ext == ".xlsx" and xlsx_snapshot(src) != xlsx_snapshot(dst):
                errs.append(f"содержимое XLSX изменилось: {f['исходный']}")
        except Exception as e:
            errs.append(f"не удалось проверить копию {f['исходный']}: {e}")
    return (not errs), errs, {"входных_файлов": len(inp), "выходных_файлов": len(out)}


# ---- запуск ----

CHECK = {".pdf": check_pdf, ".docx": check_docx, ".xlsx": check_xlsx}
REVIEW = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx"}
F_MARKED, F_CLEAN, F_UNCHECKED = "С замечаниями", "Без выявленных замечаний", "Не проверен"
F_PARTIAL = "Проверен частично"
F_ALL = (F_MARKED, F_CLEAN, F_PARTIAL, F_UNCHECKED)


def _file_status(rel, ms, problems, cov=None):
    """Статус файла в реестре (P1-MVP.4). «Без выявленных замечаний» — только если все документы файла опознаны и
    обработаны и все проверки с их участием выполнены; ни одной выполненной проверки — «Не проверен»; иначе —
    «Проверен частично». -> (статус, пояснение)."""
    if any(p["файл"] == rel and p["вид"] in ("неподдерживаемый формат", "ошибка чтения") and not p.get("страница")
           for p in problems):
        return F_UNCHECKED, "файл не прочитан"
    if any(m["вид"] == "fix" for m in ms):
        return F_MARKED, ""
    if cov is None:
        return F_CLEAN, ""
    why = []
    if cov["документов"] - cov["опознано"]:
        why.append(f"не опознано документов (страниц): {cov['документов'] - cov['опознано']}")
    if cov["не_обработано"]:
        why.append(f"не обработано документов: {cov['не_обработано']}")
    if cov["проверок_не_выполнено"]:
        why.append(f"не выполнено проверок с участием файла: {cov['проверок_не_выполнено']}")
    if not cov["проверок_выполнено"]:
        return F_UNCHECKED, "; ".join(["ни одна проверка с участием файла не выполнена"] + why)
    if why:
        return F_PARTIAL, "; ".join(why)
    return F_CLEAN, ""


def run(obj_root, out_dir, result, issues, groups):
    """Полный комплект в <out>/Документы с замечаниями: ВСЕ файлы объекта с той же структурой подпапок. Файл с
    отметками — рецензированная копия «<имя>_замечания.<расш>» (после проверки целостности); остальные — побайтные
    копии под исходными именами. Не удалось безопасно отметить — побайтная копия, замечания — в реестре."""
    obj_root, out = Path(obj_root), Path(out_dir) / DIR_NAME
    if out.exists():
        shutil.rmtree(out)
    marks = plan(result, issues, groups)
    by_file = {}
    for m in marks:
        by_file.setdefault(m["файл"], []).append(m)
    problems = result.get("чтение", {}).get("проблемы", [])
    covf = (result.get("покрытие") or {}).get("по_файлам")
    files, cache = [], {}
    for src in sorted(p for p in obj_root.rglob("*") if p.is_file()):
        rel = src.relative_to(obj_root).as_posix()
        ms = by_file.get(rel, [])
        ext = src.suffix.lower()
        h0 = sha(src)
        st, st_why = _file_status(rel, ms, problems, (covf or {}).get(rel) if covf is not None else None)
        rec = {"исходный": rel, "sha256_оригинала": h0, "статус": st, "почему_статус": st_why,
               "рецензирован": False, "отметок": 0, "замечаний_в_реестре": 0, "предупреждения": []}
        made = False
        if ms and ext in REVIEW:
            dst = out / Path(rel).parent / f"{src.stem}{SUFFIX}{src.suffix}"
            try:
                if ext == ".pdf":
                    made, warn = review_pdf(src, dst, ms, cache)
                elif ext == ".docx":
                    made, warn = review_docx(src, dst, ms)
                else:
                    made, warn = review_xlsx(src, dst, ms)
                rec["предупреждения"] += warn
                if made:
                    ok, why = CHECK[ext](src, dst)
                    rec["проверка"] = why
                    if not ok:   # не выдаём изменённую копию как готовую
                        dst.unlink()
                        made = False
                        rec["предупреждения"].append(f"проверка целостности не пройдена ({why}) — передана "
                                                     f"неизменённая копия")
                        for m in ms:
                            m.update(размещено=False, причина="проверка целостности копии не пройдена")
            except Exception as e:   # сбой на одном файле не затрагивает оригинал и остальные копии
                rec["предупреждения"].append(f"ошибка рецензирования: {e} — передана неизменённая копия")
                for m in ms:
                    m.update(размещено=False, причина=f"ошибка при создании копии: {e}")
                if dst.exists():
                    dst.unlink()
                made = False
        elif ms:
            for m in ms:
                m.update(размещено=False, причина=f"формат {ext} не рецензируется — передана неизменённая копия")
        if made:
            rec.update(рецензирован=True, копия_в_комплекте=dst.relative_to(out).as_posix(), sha256_копии=sha(dst),
                       отметок=sum(1 for m in ms if m.get("размещено") and not m.get("объединено")))
        else:
            cp = out / rel
            cp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, cp)
            rec.update(копия_в_комплекте=rel, sha256_копии=sha(cp))
        rec["замечаний_в_реестре"] = len({(m["документ"], m["поле"]) for m in ms if not m.get("размещено")
                                          and m["вид"] == "fix"})
        if ext == ".dwg":
            rec["предупреждения"].append("чертёж DWG не читается и не изменяется; вопросы по чертежу — для "
                                         "последующей интеграции с CAD")
        if sha(src) != h0:
            rec["предупреждения"].append("ВНИМАНИЕ: оригинал изменился во время рецензирования")
        files.append(rec)
    ready, errs, summ = inventory_check(obj_root, out, files)
    placed = [m for m in marks if m.get("размещено")]
    by_status = {}
    for m in placed:
        if not m.get("объединено"):
            by_status[m["статус"]] = by_status.get(m["статус"], 0) + 1
    return {"папка": str(out), "готово": ready, "ошибки_полноты": errs, "опись": summ, "файлы": files,
            "по_файлам": {s: sum(1 for f in files if f["статус"] == s) for s in F_ALL},
            "отметок": sum(by_status.values()), "по_статусам": by_status,
            "не_размещено": [{k: m.get(k) for k in ("пункт", "ID", "статус", "документ", "поле", "значение", "файл",
                                                    "причина")} for m in marks if not m.get("размещено")
                             and m["вид"] == "fix"],
            "отметки": [{k: m.get(k) for k in ("пункт", "ID", "статус", "вид", "документ", "поле", "значение", "файл",
                                               "размещено", "причина", "рамка_pdf", "страница", "ячейка",
                                               "объединено")} for m in marks],
            "откат": f"оригиналы не изменялись; чтобы убрать результат рецензирования, удалите папку «{DIR_NAME}»"}
