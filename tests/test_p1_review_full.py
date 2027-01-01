"""P1-MVP.3, доработка: полный комплект, нейтральное рецензирование, сохранность содержимого (окружение читателя).

F1 — 6 исходных файлов, замечания в 4: в папке результата все 6, два без отметок побайтно равны оригиналам; статусы
     «С замечаниями / Без выявленных замечаний / Не проверен»; опись входа и выхода сверена.
F2 — PDF из нескольких страниц: число страниц и текст сохранены.
F3 — Excel с формулами и сохранёнными результатами: книга не пересохраняется (побайтная копия), замечание — в реестре.
F4 — Word с таблицами и изображениями: рецензированная копия сохраняет таблицы, рисунки и изображения.
F5 — подписанный PDF с запретом изменений: побайтная копия, замечания — в реестре.
F6 — в комментариях и метаданных внешних копий нет «Claude», «ПТО», названий моделей ИИ и программ (кроме уже
     имевшихся в оригинале).
F7 — разделение ошибок и источников сравнения: красным — только исправляемые значения."""
import hashlib, importlib.util, json, re, shutil, tempfile, unittest, zipfile
from pathlib import Path
import helpers as H

LIBS = all(importlib.util.find_spec(m) for m in ("pdfplumber", "pypdfium2", "openpyxl", "docx", "pypdf"))
CTRL = H.ROOT / "tests" / "data" / "p1_control"
FORBIDDEN = ("Claude", "ПТО", "Anthropic", "GPT", "ChatGPT", "OpenAI", "нейросет", "openpyxl", "python-docx", "pypdf",
             "XD_", "P1-MVP")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def run_on(obj, out):
    from pto_reader.pipeline import run
    return run(obj, out)


def visible_strings(path):
    """Текст метаданных и комментариев, который видит получатель копии: PDF — Info и аннотации; DOCX/XLSX — все
    XML-части (свойства, комментарии, примечания)."""
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(str(p))
        out = [str(v) for v in (r.metadata or {}).values()]
        for pg in r.pages:
            for a in pg.get("/Annots") or []:
                a = a.get_object()
                out += [str(a.get(k, "")) for k in ("/Contents", "/T", "/Subj")]
        return "\n".join(out)
    if p.suffix.lower() in (".docx", ".xlsx"):
        with zipfile.ZipFile(p) as z:
            return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith((".xml", ".rels", ".vml")))
    return ""


def red_texts(pdf, page):
    import pdfplumber
    from pypdf import PdfReader
    out = []
    with pdfplumber.open(str(pdf)) as pp:
        h = float(pp.pages[page - 1].height)
        for a in PdfReader(str(pdf)).pages[page - 1].get("/Annots") or []:
            a = a.get_object()
            c = [float(x) for x in a.get("/C", [])]
            if len(c) == 3 and c[0] > .9 and c[1] < .4 and c[2] < .4:
                r = [float(x) for x in a["/Rect"]]
                out.append((pp.pages[page - 1].within_bbox((r[0] + .5, h - r[3] + .5, r[2] - .5, h - r[1] - .5))
                            .extract_text() or "").strip())
    return out


def green_texts(pdf, page):
    import pdfplumber
    from pypdf import PdfReader
    out = []
    with pdfplumber.open(str(pdf)) as pp:
        h = float(pp.pages[page - 1].height)
        for a in PdfReader(str(pdf)).pages[page - 1].get("/Annots") or []:
            a = a.get_object()
            c = [float(x) for x in a.get("/C", [])]
            if len(c) == 3 and c[1] > .8 and c[0] < .7:
                r = [float(x) for x in a["/Rect"]]
                out.append((pp.pages[page - 1].within_bbox((r[0] + .5, h - r[3] + .5, r[2] - .5, h - r[1] - .5))
                            .extract_text() or "").strip())
    return out


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class F1_F2_F6_F7_ControlFullSet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="p1full_"))
        cls.obj = cls.tmp / "объект"
        shutil.copytree(CTRL / "object", cls.obj)
        cls.before = {p.relative_to(cls.obj).as_posix(): sha(p) for p in cls.obj.rglob("*") if p.is_file()}
        cls.r = run_on(cls.obj, cls.tmp / "результат")
        cls.rv = cls.r["рецензирование"]
        cls.dir = Path(cls.rv["папка"])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_F1_six_files_four_with_marks_two_identical(self):
        out = sorted(p.relative_to(self.dir).as_posix() for p in self.dir.rglob("*") if p.is_file())
        self.assertEqual(len(self.before), 6)
        self.assertEqual(len(out), 6, out)
        files = {f["исходный"]: f for f in self.rv["файлы"]}
        marked = [k for k, f in files.items() if f["рецензирован"]]
        same = [k for k, f in files.items() if not f["рецензирован"]]
        self.assertEqual(len(marked), 4)
        self.assertEqual(sorted(same), ["01_ИД/АОСР_4_засыпка.docx", "02_Проект/План_трассы.dwg"])
        for k in same:
            self.assertEqual(sha(self.dir / k), self.before[k])
        st = {k: f["статус"] for k, f in files.items()}
        self.assertEqual(st["02_Проект/План_трассы.dwg"], "Не проверен")
        self.assertEqual(st["01_ИД/АОСР_4_засыпка.docx"], "Без выявленных замечаний")
        self.assertEqual(st["01_ИД/Комплект_ИД_синт.pdf"], "С замечаниями")
        self.assertEqual(st["02_Проект/РД_ЭС_синт.pdf"], "Без выявленных замечаний")   # только «для сравнения»
        self.assertTrue(self.rv["готово"])
        self.assertEqual(self.rv["опись"], {"входных_файлов": 6, "выходных_файлов": 6})
        self.assertEqual({p.relative_to(self.obj).as_posix(): sha(p) for p in self.obj.rglob("*") if p.is_file()},
                         self.before)
        import openpyxl
        wb = openpyxl.load_workbook(self.r["отчёты"]["excel"], read_only=True)
        rows = list(wb["Комплект документов"].iter_rows(values_only=True))
        wb.close()
        self.assertEqual({r[2] for r in rows[1:7]}, {"С замечаниями", "Без выявленных замечаний", "Не проверен"})

    def test_F2_multipage_pdf_preserved(self):
        from pto_reader.review import pdf_pages
        src = self.obj / "01_ИД" / "Комплект_ИД_синт.pdf"
        cp = self.dir / "01_ИД" / "Комплект_ИД_синт_замечания.pdf"
        self.assertEqual(pdf_pages(src), 10)
        self.assertEqual(pdf_pages(cp), 10)

    def test_F6_no_product_names_in_external_copies(self):
        for f in self.rv["файлы"]:
            cp, src = self.dir / f["копия_в_комплекте"], self.obj / f["исходный"]
            got, orig = visible_strings(cp), visible_strings(src)
            for w in FORBIDDEN:
                self.assertEqual(got.lower().count(w.lower()), orig.lower().count(w.lower()),
                                 f"{cp.name}: «{w}» добавлено рецензированием")
        for rep in ("word", "excel"):
            t = visible_strings(self.r["отчёты"][rep])
            for w in ("claude", "anthropic", "gpt", "openpyxl", "python-docx"):
                self.assertNotIn(w, t.lower(), (rep, w))
        from pypdf import PdfReader
        for f in self.rv["файлы"]:
            if f["рецензирован"] and f["исходный"].endswith(".pdf"):
                self.assertEqual(PdfReader(str(self.dir / f["копия_в_комплекте"])).metadata,
                                 PdfReader(str(self.obj / f["исходный"])).metadata)
                for pg in PdfReader(str(self.dir / f["копия_в_комплекте"])).pages:
                    for a in pg.get("/Annots") or []:
                        self.assertEqual(str(a.get_object()["/T"]), "Рецензия ИД")

    def test_F7_red_only_on_values_to_fix(self):
        kit = self.dir / "01_ИД" / "Комплект_ИД_синт_замечания.pdf"
        rd = self.dir / "02_Проект" / "РД_ЭС_синт_замечания.pdf"
        self.assertEqual(red_texts(rd, 2), [])
        self.assertIn("ЛСЭ-400", green_texts(rd, 2))
        p6 = red_texts(kit, 6)
        self.assertEqual([re.sub(r"\s+", "", x) for x in p6], ["«15»апреля2026"])
        self.assertIn("« 16 » апреля 2026", green_texts(kit, 3))   # дата акта № 2 — для сравнения
        p7 = red_texts(kit, 7)
        self.assertEqual(p7, ["ЛСЭ-300"])
        self.assertIn("17.04.2026", green_texts(kit, 7))
        self.assertEqual(red_texts(kit, 10), ["ЛСЭ-300"])
        for pg in range(1, 11):
            self.assertFalse(any(re.sub(r"\s+", "", x) in ("3", "№3", "2", "№2") for x in red_texts(kit, pg) + green_texts(kit, pg)))


def _cfg():
    from test_p1_mvp2 import CLEAN
    return json.loads(json.dumps(CLEAN))


X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def add_formula_with_cache(path, addr="E4", formula="SUM(E3:E3)", cached="45"):
    """Только в тестовой книге: ячейка-формула с сохранённым результатом (как у книги, сохранённой Excel)."""
    import xml.etree.ElementTree as ET
    tmp = Path(str(path) + ".tmp")
    with zipfile.ZipFile(path) as zi, zipfile.ZipFile(tmp, "w") as zo:
        for info in zi.infolist():
            raw = zi.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                ET.register_namespace("", X[1:-1])
                root = ET.fromstring(raw)
                sd = root.find(X + "sheetData")
                row = ET.SubElement(sd, X + "row", {"r": "4"})
                c = ET.SubElement(row, X + "c", {"r": addr})
                ET.SubElement(c, X + "f").text = formula
                ET.SubElement(c, X + "v").text = cached
                raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            zo.writestr(info, raw)
    tmp.replace(path)


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class F3_F4_F5_Content(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p1full2_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_F3_excel_with_formulas_kept_byte_identical(self):
        from test_p1_mvp2 import build
        c = _cfg()
        c["estimate"] = [[1, "ГЭСНм08-02-141-01", "Прокладка кабеля ВВГ 3х25 в траншее", "м", 45]]
        obj = self.tmp / "объект"
        build(obj, c)
        add_formula_with_cache(obj / "Смета.xlsx")
        h = sha(obj / "Смета.xlsx")
        r = run_on(obj, self.tmp / "рез")
        rv = r["рецензирование"]
        f = next(x for x in rv["файлы"] if x["исходный"] == "Смета.xlsx")
        self.assertFalse(f["рецензирован"])
        self.assertEqual(sha(Path(rv["папка"]) / "Смета.xlsx"), h)
        self.assertEqual(f["статус"], "С замечаниями")
        self.assertGreaterEqual(f["замечаний_в_реестре"], 1)
        self.assertTrue(any("формул" in x for x in f["предупреждения"]))
        self.assertTrue(any(x["файл"] == "Смета.xlsx" and "формул" in x["причина"] for x in rv["не_размещено"]))
        import docx
        t = "\n".join(p.text for p in docx.Document(r["отчёты"]["word"]).paragraphs)
        self.assertIn("Смета.xlsx", t)

    def test_F4_word_with_table_and_image_preserved(self):
        from test_p1_mvp2 import build
        import docx
        from docx.shared import Cm
        from PIL import Image
        c = _cfg()
        c["aosr"][1][1] = "« 10 » апреля 2026 г."    # ошибка даты в АОСР № 2
        obj = self.tmp / "объект"
        build(obj, c)
        png = self.tmp / "фото.png"
        Image.new("RGB", (40, 30), "blue").save(png)
        p = obj / "АОСР_2.docx"
        d = docx.Document(str(p))
        t = d.add_table(rows=2, cols=2)
        t.cell(0, 0).text, t.cell(1, 1).text = "Приложение", "Фото траншеи"
        d.add_picture(str(png), width=Cm(2))
        d.save(str(p))
        r = run_on(obj, self.tmp / "рез")
        rv = r["рецензирование"]
        f = next(x for x in rv["файлы"] if x["исходный"] == "АОСР_2.docx")
        self.assertTrue(f["рецензирован"], f)
        from pto_reader.review import docx_structure
        a, b = docx_structure(p), docx_structure(Path(rv["папка"]) / f["копия_в_комплекте"])
        self.assertEqual(a, b)
        self.assertEqual((a["таблиц"], a["рисунков"]), (1, 1))
        dd = docx.Document(str(Path(rv["папка"]) / f["копия_в_комплекте"]))
        self.assertTrue(list(dd.comments))
        self.assertTrue(all(cm.author == "Рецензия ИД" for cm in dd.comments))
        self.assertTrue(rv["готово"])

    def test_F5_signed_pdf_byte_copy_and_registry(self):
        from pypdf import PdfWriter
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject
        obj = self.tmp / "объект"
        shutil.copytree(CTRL / "object", obj)
        kit = obj / "01_ИД" / "Комплект_ИД_синт.pdf"
        w = PdfWriter(clone_from=str(kit))
        sig = DictionaryObject({NameObject("/Reference"): ArrayObject([DictionaryObject(
            {NameObject("/TransformParams"): DictionaryObject({NameObject("/P"): NumberObject(1)})})])})
        w._root_object[NameObject("/Perms")] = DictionaryObject({NameObject("/DocMDP"): w._add_object(sig)})
        with open(kit, "wb") as fh:
            w.write(fh)
        h = sha(kit)
        r = run_on(obj, self.tmp / "рез")
        rv = r["рецензирование"]
        f = next(x for x in rv["файлы"] if x["исходный"] == "01_ИД/Комплект_ИД_синт.pdf")
        self.assertFalse(f["рецензирован"])
        self.assertEqual(sha(Path(rv["папка"]) / "01_ИД" / "Комплект_ИД_синт.pdf"), h)
        self.assertEqual(f["статус"], "С замечаниями")
        self.assertGreaterEqual(f["замечаний_в_реестре"], 3)
        self.assertTrue(any("DocMDP" in (x["причина"] or "") for x in rv["не_размещено"]))
        self.assertTrue(rv["готово"])


if __name__ == "__main__":
    unittest.main()
