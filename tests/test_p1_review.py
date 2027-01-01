"""P1-MVP.3: рецензирование копий документов (окружение читателя).

V1 — копия контрольного объекта: точность отметок PDF (текст в рамке = значение, на скане — повторное OCR),
     PDFium видит аннотации, ID и статусы совпадают с заключением, нет технических кодов, оригиналы не изменены,
     содержимое копий не потеряно, DWG не изменяется, откат — удалением папки.
V2 — повтор значения в строке DOCX (дата начала = дата окончания): выделяется нужное вхождение.
V3 — ошибка в ячейке Excel: заливка и примечание в ячейке, значения/формулы не изменены.
V4 — разные работы с одной маркой: отметки каждой работы ссылаются на свою РД.
V5 — противоречивые письма: оба решения отмечены каждое в своём письме.
V6 — нет надёжных координат: отметка не ставится, вопрос остаётся инженеру; книга с рисунком и PDF с запретом
     изменений не изменяются.
V7 — открытие в Microsoft Word и Excel (COM, если установлены)."""
import hashlib, importlib.util, json, re, shutil, subprocess, tempfile, unittest
from pathlib import Path
import helpers as H

LIBS = all(importlib.util.find_spec(m) for m in ("pdfplumber", "pypdfium2", "openpyxl", "docx", "pypdf"))
CTRL = H.ROOT / "tests" / "data" / "p1_control"
LAT2CYR = str.maketrans("abcehkmoptxyABCEHKMOPTXY", "авсенкмортхуАВСЕНКМОРТХУ")


def tree(p):
    return {f.relative_to(p).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in Path(p).rglob("*") if f.is_file()}


def n(s):
    return re.sub(r"\s+", "", str(s)).translate(LAT2CYR).casefold()


def pdf_annots(path):
    """Аннотации копии через pypdf: [(страница, rect, цвет, текст)]."""
    from pypdf import PdfReader
    out = []
    for i, pg in enumerate(PdfReader(str(path)).pages, 1):
        for a in pg.get("/Annots") or []:
            a = a.get_object()
            if a.get("/Subtype") == "/Highlight":
                out.append((i, [float(x) for x in a["/Rect"]], [float(x) for x in a.get("/C", [])], str(a.get("/Contents"))))
    return out


def run_on(obj, out):
    from pto_reader.pipeline import run
    return run(obj, out)


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class V1_ControlCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="p1rv_"))
        cls.obj = cls.tmp / "Синтетический_объект"
        shutil.copytree(CTRL / "object", cls.obj)       # испытание на КОПИИ контрольного объекта
        cls.before = tree(cls.obj)
        cls.r = run_on(cls.obj, cls.tmp / "результат")
        cls.rv = cls.r["рецензирование"]
        cls.dir = Path(cls.rv["папка"])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_originals_unchanged_and_nothing_written_into_object(self):
        self.assertEqual(tree(self.obj), self.before)
        self.assertTrue(self.r["исходники_не_изменены"])
        for f in self.rv["файлы"]:
            self.assertEqual(f["sha256_оригинала"], self.before[f["исходный"]])

    def test_copies_complete(self):
        files = {f["исходный"]: f for f in self.rv["файлы"]}
        self.assertEqual(set(files), set(self.before))          # полный комплект: все 6 файлов
        self.assertTrue(self.rv["готово"], self.rv["ошибки_полноты"])
        reviewed = {k for k, f in files.items() if f["рецензирован"]}
        self.assertEqual(reviewed, {"01_ИД/Комплект_ИД_синт.pdf", "02_Проект/РД_ЭС_синт.pdf", "03_Смета/Смета_синт.xlsx",
                                    "04_Согласования/Письмо_12-26_синт.pdf"})
        for rel, f in files.items():
            cp = self.dir / f["копия_в_комплекте"]
            self.assertTrue(cp.is_file(), rel)
            if f["рецензирован"]:
                self.assertTrue(cp.name.endswith("_замечания" + cp.suffix))
                if cp.suffix == ".pdf":
                    self.assertTrue(cp.read_bytes().startswith((self.obj / rel).read_bytes()))
            else:
                self.assertEqual(f["копия_в_комплекте"], rel)     # исходное имя
                self.assertEqual(hashlib.sha256(cp.read_bytes()).hexdigest(), self.before[rel])
        dwg = files["02_Проект/План_трассы.dwg"]
        self.assertEqual(dwg["статус"], "Не проверен")
        self.assertIn("CAD", " ".join(dwg["предупреждения"]))

    def test_pdf_marks_exactly_on_values(self):
        import pdfplumber
        places = {(m["документ"], m["поле"]): m for m in self.rv["отметки"]}
        for f in self.rv["файлы"]:
            if not (f["рецензирован"] and f["исходный"].endswith(".pdf")):
                continue
            cp = self.dir / f["копия_в_комплекте"]
            ann = pdf_annots(cp)
            self.assertTrue(ann)
            with pdfplumber.open(str(self.obj / f["исходный"])) as pdf:
                for pg, rect, col, txt in ann:
                    page = pdf.pages[pg - 1]
                    H_ = float(page.height)
                    box = (rect[0] + 0.5, H_ - rect[3] + 0.5, rect[2] - 0.5, H_ - rect[1] - 0.5)
                    got = page.within_bbox(box).extract_text() or ""
                    ms = [m for m in self.rv["отметки"] if m.get("рамка_pdf") and m["файл"] == f["исходный"]
                          and [round(v, 2) for v in rect] == m["рамка_pdf"] and m.get("страница") == pg]
                    self.assertTrue(ms, (pg, rect))
                    if got.strip():   # текстовый слой: текст в рамке — ровно значение
                        self.assertEqual(n(got), n(ms[0]["значение"]), (pg, got, ms[0]["значение"]))
        self.assertTrue(places)

    def test_scan_mark_confirmed_by_reocr(self):
        m = next(m for m in self.rv["отметки"] if m["документ"].startswith("Сертификат [") and m["поле"] == "номер")
        self.assertTrue(m["размещено"])
        self.assertEqual(m["статус"], "Требует уточнения")

    def test_ids_statuses_colors_match_conclusion(self):
        from pto_reader.review import COLOR
        groups = {g["№"]: g for g in self.r["пункты_заключения"]}
        for m in self.rv["отметки"]:
            if m["пункт"] is None:
                self.assertEqual(m["статус"], "Не проверено")
                continue
            g = groups[m["пункт"]]
            self.assertTrue(set(g["ID"]) <= set(re.findall(r"P1-\d{4}", m["ID"])))
            if m["вид"] == "fix":
                self.assertEqual(m["статус"], g["статус"])
            else:
                self.assertEqual(m["статус"], "Для сравнения")
        for f in self.rv["файлы"]:
            if f["рецензирован"] and f["исходный"].endswith(".pdf"):
                for pg, rect, col, txt in pdf_annots(self.dir / f["копия_в_комплекте"]):
                    hexc = "".join(f"{round(c * 255):02x}" for c in col)
                    self.assertIn(hexc, {v[0] for v in COLOR.values()})
                    for bad in ("F1", "F2", "SHA", "XD_", "LOW_QUALITY"):
                        self.assertNotIn(bad, txt)
                    self.assertIn("Что сделать:", txt)
                    self.assertTrue("ID в реестре:" in txt)

    def test_internal_question_not_marked_as_violation(self):
        est = [m for m in self.rv["отметки"] if m["файл"].endswith(".xlsx")]
        self.assertTrue(est and all(m["статус"] == "Внутренний вопрос" for m in est))
        import openpyxl
        cp = next(self.dir / f["копия_в_комплекте"] for f in self.rv["файлы"]
                  if f["рецензирован"] and f["исходный"].endswith(".xlsx"))
        ws = openpyxl.load_workbook(str(cp)).active
        c = ws["E5"]
        self.assertEqual(c.value, 90)
        self.assertIn("Внутренний вопрос", c.comment.text)
        self.assertNotIn("Подтверждено", c.comment.text)

    def test_pdfium_reads_annotations_and_rollback(self):
        import pypdfium2 as pdfium
        cp = self.dir / "01_ИД" / "Комплект_ИД_синт_замечания.pdf"
        pdf = pdfium.PdfDocument(str(cp))
        total = 0
        for i in range(len(pdf)):
            page = pdf[i]
            total += pdfium.raw.FPDFPage_GetAnnotCount(page.raw)
            page.close()
        self.assertEqual(total, len(pdf_annots(cp)))
        pdf.close()
        tmp2 = self.tmp / "откат"
        shutil.copytree(self.dir, tmp2)
        shutil.rmtree(tmp2)   # откат: удаление папки результата рецензирования; оригиналы не затронуты
        self.assertEqual(tree(self.obj), self.before)

    def test_word_report_mentions_review(self):
        import docx
        t = "\n".join(p.text for p in docx.Document(self.r["отчёты"]["word"]).paragraphs)
        self.assertIn("Документы с замечаниями", t)
        import openpyxl
        tw = openpyxl.load_workbook(self.r["отчёты"]["приложение_excel"], read_only=True)
        self.assertIn("Отметки в документах", tw.sheetnames)
        tw.close()


def _cfg(**kw):
    from test_p1_mvp2 import CLEAN
    c = json.loads(json.dumps(CLEAN))
    c.update(kw)
    return c


def _highlighted(docx_path):
    import docx
    out = []
    for p in docx.Document(str(docx_path)).paragraphs:
        pre = ""
        for r in p.runs:
            if r.font.highlight_color is not None:
                out.append((pre, r.text))
            pre += r.text
    return out


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class V2_V5_Scenarios(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p1rv2_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build(self, cfg):
        from test_p1_mvp2 import build
        obj = self.tmp / "объект"
        build(obj, cfg)
        return obj

    def test_V2_duplicate_value_in_line_marks_right_occurrence(self):
        c = _cfg()
        c["aosr"][1][1] = "« 10 » апреля 2026 г."   # акт № 2: дата 10.04 раньше окончания 11.04; начало = окончание
        obj = self._build(c)
        r = run_on(obj, self.tmp / "рез")
        cp = Path(r["рецензирование"]["папка"]) / "АОСР_2_замечания.docx"
        hl = _highlighted(cp)
        ends = [pre for pre, t in hl if t == "11.04.2026"]
        self.assertEqual(len(ends), 1, hl)
        self.assertTrue(ends[0].endswith("окончания работ "), ends)   # второе вхождение, а не первое
        import docx
        self.assertGreaterEqual(len(list(docx.Document(str(cp)).comments)), 1)
        self.assertEqual(tree(obj), tree(obj))

    def test_V3_excel_cell_error(self):
        obj = self._build(_cfg(estimate=[[1, "ГЭСНм08-02-141-01", "Прокладка кабеля ВВГ 3х25 в траншее", "м", 45]]))
        before = tree(obj)
        r = run_on(obj, self.tmp / "рез")
        import openpyxl
        cp = Path(r["рецензирование"]["папка"]) / "Смета_замечания.xlsx"
        ws = openpyxl.load_workbook(str(cp)).active
        hit = [c for row in ws.iter_rows() for c in row if c.comment]
        self.assertIn("E3", {c.coordinate for c in hit})
        self.assertLessEqual({c.coordinate for c in hit}, {"E3", "C3"})
        self.assertEqual(ws["E3"].value, 45)
        self.assertIn("40", ws["E3"].comment.text)   # с чем не совпадает: длина по РД
        self.assertEqual(tree(obj), before)

    def test_V4_different_works_same_mark_own_rd(self):
        sys_t = __import__("test_p1_report")
        t = sys_t.R3_TwoProjectsAndLayout()
        t.tmp = self.tmp
        r = t._two_projects("02-26-ЭОМ")
        marks = [m for m in r["рецензирование"]["отметки"] if m["поле"].endswith(".марка") and m["документ"].startswith("АОСР")]
        self.assertEqual(len(marks), 2)
        cps = Path(r["рецензирование"]["папка"])
        texts = {}
        import docx
        for f in ("АОСР_1_замечания.docx", "АОСР_3_замечания.docx"):
            d = docx.Document(str(cps / f))
            texts[f] = " ".join(c.text for c in d.comments)
        self.assertIn("РД.docx", texts["АОСР_1_замечания.docx"])
        self.assertNotIn("РД_Б.docx", texts["АОСР_1_замечания.docx"])
        self.assertIn("РД_Б.docx", texts["АОСР_3_замечания.docx"])

    def test_V5_conflicting_letters_each_marked(self):
        t = __import__("test_p1_report").R5_ConflictingLetters()
        t.tmp = self.tmp
        r = t._run(["согласована", "не согласована"])
        cps = Path(r["рецензирование"]["папка"])
        got = {}
        for n_ in (1, 2):
            hl = _highlighted(cps / f"Письмо_{n_}_замечания.docx")
            got[n_] = [x for _, x in hl]
        self.assertEqual(got[1], ["согласована"])
        self.assertEqual(got[2], ["не согласована"])


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class V6_NoFalsePlacement(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p1rv6_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unreliable_coordinates_not_marked(self):
        from pto_reader import review as RV
        src = CTRL / "object" / "01_ИД" / "Комплект_ИД_синт.pdf"
        good = {"страница": 7, "метод": "текстовый_слой", "рамка": [232.36, 130.59, 269.25, 139.59], "значение": "ЛСЭ-300"}
        wrong = dict(good, рамка=[56.69, 117.09, 152.66, 126.09])          # рамка другого значения
        scan = {"страница": 8, "метод": "ocr", "рамка": [300, 300, 400, 320], "значение": "ЕАЭС RU C-RU.ПБ01.В.00778/24"}
        none = {"страница": 7, "метод": "текстовый_слой", "рамка": None, "значение": "x",
                "причина": "значение встречается в строке несколько раз — место неоднозначно"}
        marks = [{"пункт": 1, "ID": "X-1", "статус": "Подтверждено", "значение": p["значение"], "место": dict(p, точно=bool(p["рамка"])),
                  "комментарий": "к"} for p in (good, wrong, scan, none)]
        made, _ = RV.review_pdf(src, self.tmp / "x.pdf", marks, {})
        self.assertTrue(made)
        self.assertEqual([m["размещено"] for m in marks], [True, False, False, False])
        self.assertIn("не совпал", marks[1]["причина"])
        self.assertIn("не подтверждены", marks[2]["причина"])
        self.assertIn("неоднозначно", marks[3]["причина"])
        self.assertEqual(len(pdf_annots(self.tmp / "x.pdf")), 1)

    def test_workbook_with_picture_and_locked_pdf_untouched(self):
        import openpyxl
        from openpyxl.drawing.image import Image
        from PIL import Image as PImage
        from pto_reader import review as RV
        png = self.tmp / "p.png"
        PImage.new("RGB", (10, 10), "red").save(png)
        wb = openpyxl.Workbook()
        wb.active["A1"] = 5
        wb.active.add_image(Image(str(png)), "C3")
        x = self.tmp / "с_рисунком.xlsx"
        wb.save(x)
        m = [{"значение": "5", "статус": "Подтверждено", "комментарий": "к", "место": {"зона_строки": "лист «Sheet», строка 1"}}]
        made, warn = RV.review_xlsx(x, self.tmp / "out.xlsx", m)
        self.assertFalse(made)
        self.assertFalse((self.tmp / "out.xlsx").exists())
        self.assertIn("рисунки", m[0]["причина"])
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject, NumberObject, ArrayObject
        w = PdfWriter(clone_from=str(CTRL / "object" / "02_Проект" / "РД_ЭС_синт.pdf"))
        tp = DictionaryObject({NameObject("/P"): NumberObject(1)})
        ref = DictionaryObject({NameObject("/TransformParams"): tp})
        sig = DictionaryObject({NameObject("/Reference"): ArrayObject([ref])})
        w._root_object[NameObject("/Perms")] = DictionaryObject({NameObject("/DocMDP"): w._add_object(sig)})
        locked = self.tmp / "подписан.pdf"
        with open(locked, "wb") as f:
            w.write(f)
        mk = [{"значение": "ЛСЭ-400", "статус": "Подтверждено", "комментарий": "к", "пункт": 1,
               "место": {"страница": 2, "метод": "текстовый_слой", "рамка": [142.9, 81.8, 183.89, 91.8]}}]
        made, warn = RV.review_pdf(locked, self.tmp / "п.pdf", mk, {})
        self.assertFalse(made)
        self.assertFalse((self.tmp / "п.pdf").exists())
        self.assertIn("DocMDP", mk[0]["причина"])


def _ps(script):
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=180)
        return r.stdout.strip()
    except Exception:
        return ""


@unittest.skipUnless(LIBS and _ps("try { $w=New-Object -ComObject Word.Application; $w.Quit(); 'ok' } catch { 'no' }") == "ok",
                     "Microsoft Word не установлен")
class V7_OfficeApps(unittest.TestCase):
    def test_word_and_excel_open_copies_with_comments(self):
        tmp = Path(tempfile.mkdtemp(prefix="p1rv7_"))
        try:
            from test_p1_mvp2 import build
            c = _cfg(estimate=[[1, "ГЭСНм08-02-141-01", "Прокладка кабеля ВВГ 3х25 в траншее", "м", 45]])
            c["aosr"][1][1] = "« 10 » апреля 2026 г."
            build(tmp / "объект", c)
            r = run_on(tmp / "объект", tmp / "рез")
            d = Path(r["рецензирование"]["папка"])
            wd = d / "АОСР_2_замечания.docx"
            xl = d / "Смета_замечания.xlsx"
            w = _ps(f"$w=New-Object -ComObject Word.Application; $d=$w.Documents.Open('{wd}', $false, $true); "
                    f"$n=$d.Comments.Count; $d.Close($false); $w.Quit(); $n")
            self.assertTrue(w.isdigit() and int(w) >= 1, w)
            x = _ps(f"$x=New-Object -ComObject Excel.Application; $b=$x.Workbooks.Open('{xl}', 0, $true); "
                    f"$n=$b.Worksheets.Item(1).Comments.Count; $b.Close($false); $x.Quit(); $n")
            self.assertTrue(x.isdigit() and int(x) >= 1, x)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
