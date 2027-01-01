"""Чтение страниц: текстовый слой PDF (строки с рамками), OCR сканов (Tesseract), DOCX и XLSX как «страницы» строк.

Строка: {"text", "bbox": [x0, y0, x1, y1] в пунктах PDF от верхнего левого угла (для OCR — пересчёт из пикселей),
"conf": 0..1, "method"}. Страница: {"page", "method", "lines", "chars"}."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

MIN_TEXT_CHARS = 40          # меньше символов в текстовом слое — страница считается сканом
OCR_DPI = 300
TEXT_LAYER_CONF = 0.99

_TESS_DIRS = [Path(r"C:\Program Files\Tesseract-OCR"), Path(r"C:\Program Files (x86)\Tesseract-OCR")]
def _best_dirs():
    """Где искать модели best (P1-MVP.4): явный путь PTO_TESSDATA; окружение, из которого запущен Python
    (Claude_PTO_1.4_env/Scripts/python.exe -> Claude_PTO_1.4_env/tessdata_best) — не зависит от папки, куда
    распакована программа; рядом с папкой программы; стандартное окружение C:/PTO-AI/Claude_PTO_1.4_env."""
    env = os.environ.get("PTO_TESSDATA", "")
    exe_env = Path(sys.executable).resolve().parent
    out = [Path(env)] if env else []
    out += [exe_env.parent / "tessdata_best", exe_env / "tessdata_best",
            Path(__file__).resolve().parent.parent.parent / "Claude_PTO_1.4_env" / "tessdata_best",
            Path("C:/PTO-AI") / "Claude_PTO_1.4_env" / "tessdata_best"]
    return out


# текст для внешних отчётов (Word, Excel, Markdown, окно): без путей и названий программ (E01, P1-MVP.4)
OCR_FALLBACK = ("модель распознавания повышенной точности недоступна — использована стандартная модель; качество "
                "распознавания сканов ниже, значения со сканов требуют дополнительной сверки")


def ocr_choice():
    """Явный выбор модели OCR. -> {"tesseract", "каталог", "модели": «best» | «fast», "запрошено", "причина"}.
    По умолчанию запрашивается best; fast — только по явному выбору PTO_OCR_MODEL=fast или если best не найдена —
    тогда причина замены указывается в отчёте (молчаливой замены нет)."""
    exe = shutil.which("tesseract")
    if not exe:
        exe = next((str(d / "tesseract.exe") for d in _TESS_DIRS if (d / "tesseract.exe").is_file()), None)
    want = os.environ.get("PTO_OCR_MODEL", "").lower() or "best"
    if want == "fast":
        return {"tesseract": exe, "каталог": None, "модели": "fast", "запрошено": "fast",
                "причина": "выбрано явно (PTO_OCR_MODEL=fast)"}
    dirs = _best_dirs()
    best = next((d for d in dirs if (d / "rus.traineddata").is_file()), None)
    if best:
        return {"tesseract": exe, "каталог": str(best), "модели": "best", "запрошено": "best", "причина": ""}
    return {"tesseract": exe, "каталог": None, "модели": "fast", "запрошено": "best",
            "причина": OCR_FALLBACK,
            "диагностика": "проверены каталоги моделей best: " + "; ".join(str(d) for d in dirs)}


def tesseract():
    """-> (путь к tesseract.exe | None, каталог моделей | None, «best» | «fast»)."""
    c = ocr_choice()
    return c["tesseract"], c["каталог"], c["модели"]


def read_pdf(path):
    import pdfplumber
    pages = []
    with pdfplumber.open(str(path)) as pdf:
        for i, pg in enumerate(pdf.pages, 1):
            lines = []
            for ln in pg.extract_text_lines(layout=False, strip=True, return_chars=True):
                t = " ".join(ln["text"].split())
                if t:
                    # символы без пробелов с рамками — для точной рамки значения внутри строки (char_box)
                    ch = [(c["text"], c["x0"], c["top"], c["x1"], c["bottom"]) for c in ln.get("chars", [])
                          if c["text"].strip()]
                    lines.append({"text": t, "bbox": [round(ln["x0"], 1), round(ln["top"], 1), round(ln["x1"], 1),
                                                       round(ln["bottom"], 1)], "conf": TEXT_LAYER_CONF,
                                  "method": "текстовый_слой", "chars_nb": ch})
            chars = sum(len(l["text"]) for l in lines)
            pages.append({"page": i, "method": "текстовый_слой", "lines": lines, "chars": chars,
                          "size": [round(pg.width, 1), round(pg.height, 1)]})
    scans = [p for p in pages if p["chars"] < MIN_TEXT_CHARS]
    if scans:
        ocr_pages(path, scans)
    return pages


def ocr_pages(path, pages):
    """OCR страниц без текстового слоя: рендер pypdfium2 → Tesseract (TSV). Отсутствие Tesseract — сообщение."""
    import pypdfium2 as pdfium
    exe, tessdata, model = tesseract()
    doc = pdfium.PdfDocument(str(path))
    tmp = Path(tempfile.mkdtemp(prefix="pto_ocr_"))
    try:
        for p in pages:
            p["method"] = f"ocr_tesseract_{model}"
            if not exe:
                p["error"] = "Tesseract не найден — скан не прочитан (установите Tesseract OCR 5 с языком rus)"
                continue
            img = doc[p["page"] - 1].render(scale=OCR_DPI / 72).to_pil()
            f = tmp / f"p{p['page']}.png"
            img.save(f)
            cmd = [exe, str(f), "stdout", "-l", "rus+eng", "--psm", "4"] + (["--tessdata-dir", tessdata] if tessdata else []) + ["tsv"]
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
            if r.returncode:
                p["error"] = "ошибка OCR: " + r.stderr.strip()[-200:]
                continue
            k = 72 / OCR_DPI
            groups = {}
            for row in r.stdout.splitlines()[1:]:
                c = row.split("\t")
                if len(c) < 12 or not c[11].strip() or c[10] in ("-1", ""):
                    continue
                key = (c[2], c[3], c[4])
                x, y, w, h, conf = int(c[6]), int(c[7]), int(c[8]), int(c[9]), float(c[10])
                g = groups.setdefault(key, {"words": [], "box": [x, y, x + w, y + h], "conf": [], "wb": []})
                g["words"].append(c[11])
                g["wb"].append([x, y, x + w, y + h])
                g["conf"].append(conf)
                b = g["box"]
                g["box"] = [min(b[0], x), min(b[1], y), max(b[2], x + w), max(b[3], y + h)]
            lines = []
            for g in sorted(groups.values(), key=lambda g: (g["box"][1], g["box"][0])):
                lines.append({"text": " ".join(g["words"]), "bbox": [round(v * k, 1) for v in g["box"]],
                              "conf": round(sum(g["conf"]) / len(g["conf"]) / 100, 3), "method": p["method"],
                              # рамки слов OCR (пункты PDF) — для отметки значения внутри строки скана
                              "words": [{"text": w, "bbox": [round(v * k, 1) for v in b]}
                                        for w, b in zip(g["words"], g["wb"])]})
            p["lines"], p["chars"] = lines, sum(len(l["text"]) for l in lines)
            p["ocr_engine"] = {"tesseract": exe, "модели": model, "dpi": OCR_DPI}
    finally:
        doc.close()   # на Windows незакрытый документ блокирует PDF-файл
        shutil.rmtree(tmp, ignore_errors=True)


def ocr_words(path, page_numbers):
    """Независимое чтение ИЗОБРАЖЕНИЯ страниц с текстовым слоем (для сверки «текстовый слой ↔ видимое изображение»).
    -> {страница: [{"text", "bbox" (пункты PDF), "line": ключ строки OCR, "conf"}]} или {"_error": ...}."""
    import pypdfium2 as pdfium
    exe, tessdata, model = tesseract()
    if not exe:
        return {"_error": "Tesseract не найден — сверка текстового слоя с изображением не выполнена"}
    doc = pdfium.PdfDocument(str(path))
    tmp = Path(tempfile.mkdtemp(prefix="pto_ocrw_"))
    out = {"_model": model}
    try:
        for pg in page_numbers:
            img = doc[pg - 1].render(scale=OCR_DPI / 72).to_pil()
            f = tmp / f"p{pg}.png"
            img.save(f)
            cmd = [exe, str(f), "stdout", "-l", "rus+eng", "--psm", "4"] + (["--tessdata-dir", tessdata] if tessdata else []) + ["tsv"]
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
            if r.returncode:
                out[pg] = []
                continue
            k = 72 / OCR_DPI
            words = []
            for row in r.stdout.splitlines()[1:]:
                c = row.split("\t")
                if len(c) < 12 or not c[11].strip() or c[10] in ("-1", ""):
                    continue
                x, y, w, h = int(c[6]), int(c[7]), int(c[8]), int(c[9])
                words.append({"text": c[11], "bbox": [x * k, y * k, (x + w) * k, (y + h) * k],
                              "line": (c[2], c[3], c[4]), "conf": float(c[10]) / 100})
            out[pg] = words
    finally:
        doc.close()   # на Windows незакрытый документ блокирует PDF-файл
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def value_start(line, raw, start=None):
    """Начало фрагмента raw в строке: заданное смещение (если текст там совпадает) или ЕДИНСТВЕННОЕ вхождение.
    Несколько вхождений без смещения — None: место неоднозначно, первое совпадение не выбирается."""
    t = line["text"]
    if not raw:
        return None
    if start is not None and t[start:start + len(raw)] == raw:
        return start
    return t.find(raw) if t.count(raw) == 1 else None


def char_box(line, raw, start=None):
    """Рамка дословного фрагмента raw внутри строки текстового слоя по рамкам символов. None — если фрагмента нет,
    место неоднозначно или символы строки не совпадают с её текстом (тогда точная привязка не выполняется)."""
    ch = line.get("chars_nb")
    t = line["text"]
    i = value_start(line, raw, start)
    if not ch or i is None:
        return None
    if "".join(c[0] for c in ch) != "".join(t.split()):
        return None
    a = len("".join(t[:i].split()))
    n = len("".join(raw.split()))
    sel = ch[a:a + n]
    if len(sel) != n or "".join(c[0] for c in sel) != "".join(raw.split()):
        return None
    return [round(min(c[1] for c in sel), 2), round(min(c[2] for c in sel), 2), round(max(c[3] for c in sel), 2),
            round(max(c[4] for c in sel), 2)]


def word_box(line, raw, start=None):
    """Рамка значения на скане по рамкам слов OCR строки (слова, которые пересекает фрагмент). None — нет слов или
    место неоднозначно."""
    ws = line.get("words")
    i = value_start(line, raw, start)
    if not ws or i is None or " ".join(w["text"] for w in ws) != line["text"]:
        return None
    pos, sel = 0, []
    for w in ws:
        a, b = pos, pos + len(w["text"])
        if a < i + len(raw) and b > i:
            sel.append(w["bbox"])
        pos = b + 1
    if not sel:
        return None
    return [min(b[0] for b in sel), min(b[1] for b in sel), max(b[2] for b in sel), max(b[3] for b in sel)]


def ocr_crops(path, requests):
    """Независимое OCR-чтение изображения точно в рамках значений текстового слоя. requests: {страница: [(id, рамка)]}.
    Каждая рамка вырезается из изображения страницы (300 dpi) и ставится на белое поле отдельной строкой — соседний
    текст в чтение не попадает. Один вызов Tesseract на страницу. -> {id: текст} или {"_error": ...}."""
    import pypdfium2 as pdfium
    from PIL import Image
    exe, tessdata, model = tesseract()
    if not exe:
        return {"_error": "Tesseract не найден — сверка текстового слоя с изображением не выполнена"}
    doc = pdfium.PdfDocument(str(path))
    tmp = Path(tempfile.mkdtemp(prefix="pto_ocrc_"))
    out, k, M, G = {}, OCR_DPI / 72, 60, 70
    try:
        for pg, reqs in requests.items():
            img = doc[pg - 1].render(scale=k).to_pil().convert("L")
            crops = []
            for rid, b in reqs:
                box = (int(b[0] * k) - 2, int(b[1] * k) - 3, int(b[2] * k) + 3, int(b[3] * k) + 3)
                crops.append((rid, img.crop(box)))
            W = max(c.width for _, c in crops) + 2 * M
            H = sum(c.height + G for _, c in crops) + G
            canvas = Image.new("L", (W, H), 255)
            spans, y = [], G
            for rid, c in crops:
                canvas.paste(c, (M, y))
                spans.append((rid, y - G // 2, y + c.height + G // 2))
                y += c.height + G
            f = tmp / f"c{pg}.png"
            canvas.save(f)
            cmd = [exe, str(f), "stdout", "-l", "rus+eng", "--psm", "4"] + (["--tessdata-dir", tessdata] if tessdata else []) + ["tsv"]
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
            words = {rid: [] for rid, _, _ in spans}
            for row in (r.stdout.splitlines()[1:] if not r.returncode else []):
                c = row.split("\t")
                if len(c) < 12 or not c[11].strip() or c[10] in ("-1", ""):
                    continue
                x, yy, w, h = int(c[6]), int(c[7]), int(c[8]), int(c[9])
                cy = yy + h / 2
                for rid, a, b in spans:
                    if a <= cy < b:
                        words[rid].append((x, c[11]))
                        break
            for rid, ws in words.items():
                out[rid] = " ".join(t for _, t in sorted(ws))
    finally:
        doc.close()   # на Windows незакрытый документ блокирует PDF-файл
        shutil.rmtree(tmp, ignore_errors=True)
    out["_model"] = model
    return out


def region_text(words, bbox, tol=1.5):
    """Текст OCR в рамке: слова, центр которых внутри рамки (с допуском), по строкам OCR сверху вниз, слева направо."""
    x0, y0, x1, y1 = bbox[0] - tol, bbox[1] - tol, bbox[2] + tol, bbox[3] + tol
    lines = {}
    for w in words:
        cx, cy = (w["bbox"][0] + w["bbox"][2]) / 2, (w["bbox"][1] + w["bbox"][3]) / 2
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            lines.setdefault(w["line"], []).append(w)
    ordered = sorted(lines.values(), key=lambda ws: min(w["bbox"][1] for w in ws))
    return " ".join(" ".join(w["text"] for w in sorted(ws, key=lambda w: w["bbox"][0])) for ws in ordered)


W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# элементы DOCX, текст которых этот читатель не извлекает или извлекает не полностью — сообщаются явно (P1A05)
DOCX_UNSUPPORTED = {
    "txbxContent": "надписи (текстовые поля) — текст внутри не прочитан",
    "drawing": "рисунки или вставленные изображения — изображение не распознаётся",
    "pict": "рисунки VML — изображение не распознаётся",
    "object": "внедрённые объекты (OLE) — содержимое не прочитано",
    "footnoteReference": "сноски — текст сносок не прочитан",
    "endnoteReference": "концевые сноски — текст не прочитан",
    "commentReference": "примечания рецензента — не прочитаны",
    "altChunk": "вложенный документ (altChunk) — не прочитан",
}


def _wt(el):
    """Текст элемента без содержимого надписей (оно не относится к потоку абзаца и сообщается отдельно)."""
    out = []
    for x in el.iter(W_NS + "t"):
        anc, inside = x.getparent(), False
        while anc is not None and anc is not el:
            if anc.tag == W_NS + "txbxContent":
                inside = True
                break
            anc = anc.getparent()
        if not inside:
            out.append(x.text or "")
    return " ".join("".join(out).split())


def _docx_table(tbl, path_label, lines):
    """Строки таблицы: каждая непустая ячейка — строка с координатами «таблица N, строка r, столбец c».
    Объединённые ячейки: горизонтальное объединение — один адрес с охватом столбцов, продолжение вертикального
    объединения не дублируется; вложенные таблицы — с составным адресом."""
    for r, tr in enumerate(tbl.iterchildren(W_NS + "tr"), 1):
        col = 0
        for tc in tr.iterchildren(W_NS + "tc"):
            pr = tc.find(W_NS + "tcPr")
            span, vcont = 1, False
            if pr is not None:
                gs = pr.find(W_NS + "gridSpan")
                if gs is not None:
                    span = int(gs.get(W_NS + "val", "1") or 1)
                vm = pr.find(W_NS + "vMerge")
                vcont = vm is not None and vm.get(W_NS + "val") in (None, "continue")
            c0 = col + 1
            col += span
            addr = f"{path_label}, строка {r}, столбец {c0}" + (f"–{col}" if span > 1 else "")
            if not vcont:
                t = " ".join(_wt(p) for p in tc.iterchildren(W_NS + "p") if _wt(p))
                if t:
                    lines.append({"text": t, "bbox": None, "zone": addr, "conf": TEXT_LAYER_CONF, "method": "docx",
                                  "cell": {"таблица": path_label, "строка": r, "столбец": c0, "охват": span}})
            for k, sub in enumerate(tc.iterchildren(W_NS + "tbl"), 1):
                _docx_table(sub, f"{addr} → вложенная таблица {k}", lines)


def read_docx(path):
    """DOCX: абзацы и таблицы в порядке документа (P1A05), колонтитулы отдельными зонами. Элементы, текст которых не
    извлекается (надписи, рисунки, OLE, сноски), перечисляются в «warnings» страницы — неполнота чтения явная."""
    import docx
    d = docx.Document(str(path))
    lines = []
    pn = tn = sn = 0
    for el in d.element.body.iterchildren():
        tag = el.tag.replace(W_NS, "") if isinstance(el.tag, str) else ""
        if tag == "p":
            pn += 1
            t = _wt(el)
            if t:
                lines.append({"text": t, "bbox": None, "zone": f"абзац {pn}", "conf": TEXT_LAYER_CONF, "method": "docx"})
        elif tag == "tbl":
            tn += 1
            _docx_table(el, f"таблица {tn}", lines)
        elif tag == "sdt":
            sn += 1
            t = _wt(el)
            if t:
                lines.append({"text": t, "bbox": None, "zone": f"элемент управления содержимым {sn}",
                              "conf": TEXT_LAYER_CONF, "method": "docx"})
    for i, sec in enumerate(d.sections, 1):
        for kind, part in (("верхний колонтитул", sec.header), ("нижний колонтитул", sec.footer)):
            try:
                if i > 1 and part.is_linked_to_previous:
                    continue
                for j, p in enumerate(part.paragraphs, 1):
                    t = " ".join(p.text.split())
                    if t:
                        lines.append({"text": t, "bbox": None, "zone": f"{kind} раздела {i}, абзац {j}",
                                      "conf": TEXT_LAYER_CONF, "method": "docx"})
            except Exception:  # колонтитул повреждён — не останавливает чтение
                pass
    warnings = []
    for tag, msg in DOCX_UNSUPPORTED.items():
        n = sum(1 for x in d.element.body.iter() if isinstance(x.tag, str) and x.tag.endswith("}" + tag))
        if n:
            warnings.append(f"неполное чтение DOCX: {msg} (элементов: {n})")
    return [{"page": 1, "method": "docx", "lines": lines, "chars": sum(len(l["text"]) for l in lines),
             "warnings": warnings}]


def read_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    try:
        return _xlsx_pages(wb)
    finally:
        wb.close()   # режим read_only держит файл открытым — на Windows это блокирует исходную книгу


def _xlsx_pages(wb):
    pages = []
    for i, ws in enumerate(wb.worksheets, 1):
        rows = []
        for r in ws.iter_rows():
            cells = [(c.coordinate, c.value) for c in r if c.value is not None and str(c.value).strip()]
            if cells:
                rows.append({"text": " | ".join(str(v) for _, v in cells), "cells": [(k, v) for k, v in cells],
                             "bbox": None, "zone": f"лист «{ws.title}», строка {r[0].row}", "conf": TEXT_LAYER_CONF,
                             "method": "xlsx"})
        pages.append({"page": i, "method": "xlsx", "sheet": ws.title, "lines": rows, "chars": sum(len(x["text"]) for x in rows)})
    return pages
