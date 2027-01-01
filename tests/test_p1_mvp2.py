"""P1-MVP.2: интеграция читателя с ядром и междокументные проверки (окружение читателя):

    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/run_tests_p1.py

M1 — сквозной путь на контрольном комплекте: все предусмотренные ошибки найдены, лишних замечаний нет, у каждого
источника — проверяемое происхождение, OCR не выше F1, нарушения не объявляются.
M2 — чистый объект (DOCX/XLSX) без ошибок → ни одного замечания; по одной внесённой ошибке → ровно одно ожидаемое
замечание (положительный и мутационный контроль правил, а не подгонка под комплект).
M3 — правила чтения: отрицание в письме, OCR с высокой уверенностью, таблицы DOCX, оценщик."""
import hashlib, importlib.util, json, re, shutil, tempfile, unittest
from pathlib import Path
import helpers as H

LIBS = all(importlib.util.find_spec(m) for m in ("pdfplumber", "pypdfium2", "openpyxl", "docx"))
CTRL = H.ROOT / "tests" / "data" / "p1_control"


def _norm(s):
    return " ".join(str(s).split()).casefold()


def match(exp, i):
    if i["правило"] != exp["правило"] or i["класс"] not in exp["классы"]:
        return False
    if not all(any(d in l for l in i["документы"]) for d in exp["документы"]):
        return False
    if exp.get("аудитория") and i["аудитория"] != exp["аудитория"]:
        return False
    if not all(t in i["заголовок"] for t in exp.get("в_тексте", [])):
        return False
    notes = " ".join(i["примечания"] + i["причины_класса"])
    return all(_norm(t) in _norm(notes) for t in exp.get("в_примечаниях", []))


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя — tools/run_tests_p1.py")
class M1_ControlPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pto_reader.pipeline import run
        cls.before = {p.relative_to(CTRL).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in (CTRL / "object").rglob("*") if p.is_file()}
        cls.tmp = Path(tempfile.mkdtemp(prefix="p1mvp2_"))
        cls.res = run(CTRL / "object", cls.tmp / "результат")
        cls.issues = cls.res["замечания"]
        cls.exp = json.loads((CTRL / "expected_findings.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_expected_found(self):
        missing = [e for e in self.exp["ожидаемые"] if not any(match(e, i) for i in self.issues)]
        self.assertEqual(missing, [], [(i["правило"], i["класс"], i["заголовок"]) for i in self.issues])

    def test_no_unexpected_findings(self):
        extra = [i for i in self.issues if not any(match(e, i) for e in self.exp["ожидаемые"])]
        self.assertEqual(extra, [])

    def test_no_violation_declared(self):
        self.assertFalse([i for i in self.issues if i["класс"] in self.exp["запрещённые_классы"]])
        for rule, cl in self.exp["ограничения"].items():
            for i in self.issues:
                if i["правило"] == rule:
                    self.assertEqual(i["класс"], cl, i["заголовок"])

    def test_every_source_traceable(self):
        obj = CTRL / "object"
        for i in self.issues:
            self.assertTrue(i["источники"], i["ID"])
            self.assertTrue(i["действие"].strip(), i["ID"])
            for s in i["источники"] + i["контекст"]:
                self.assertEqual(hashlib.sha256((obj / s["файл"]).read_bytes()).hexdigest(), s["sha256"])
                self.assertTrue(s["стр_файла"] and s["зона"] and s["метод"] and s["запуск"], s)
                self.assertTrue(s["источник"].startswith("reader:"), s)
                self.assertTrue(s["цитата_подтверждена"], s)
                v = re.sub(r"\s+", "", s["значение"])
                self.assertIn(v, re.sub(r"\s+", "", s["цитата"]), s)

    def test_ocr_never_above_F1(self):
        from pto_core.store import Store
        st = Store.open(self.res["проверка"])
        try:
            for f in st.q("SELECT * FROM fact"):
                runs = {st.get("reader_run", st.get("evidence", e)["reader_run_id"])["method"]
                        for e in json.loads(f["evidence_json"])}
                if runs == {"ocr"}:
                    self.assertLessEqual(f["F"], 1, f["key"])
                    self.assertIn("LOW_QUALITY", f["flags_json"], f["key"])
            self.assertFalse(st.q("SELECT id FROM evidence WHERE method='человек'"), "F3 создаётся только инженером")
        finally:
            st.close()

    def test_integrity_and_originals(self):
        self.assertTrue(self.res["целостность_журнала"] and self.res["происхождение_подтверждено"]
                        and self.res["исходники_не_изменены"], self.res["ошибки_происхождения"])
        after = {p.relative_to(CTRL).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in (CTRL / "object").rglob("*") if p.is_file()}
        self.assertEqual(self.before, after)

    def test_reports(self):
        import openpyxl
        for k in ("word", "excel", "markdown"):
            self.assertTrue(Path(self.res["отчёты"][k]).is_file(), k)
        wb = openpyxl.load_workbook(self.res["отчёты"]["excel"], read_only=True)
        self.assertEqual(wb.sheetnames, ["Замечания", "Покрытие проверки", "Ручная проверка", "Комплект документов", "О формате"])
        wb.close()
        wb = openpyxl.load_workbook(self.res["отчёты"]["приложение_excel"], read_only=True)
        self.assertEqual(wb.sheetnames, ["Сигналы системы", "Доказательства", "Проверено", "Чтение",
                                          "Отметки в документах", "Опись копий"])
        wb.close()

    def test_negation_from_letter_wording(self):
        rd = [i for i in self.issues if i["правило"] == "XD_MARK_RD"]
        self.assertTrue(rd)
        for i in rd:
            ctx = [s for s in i["контекст"] if s["поле"].endswith(".решение")]
            self.assertTrue(ctx and re.search(r"не\s+согласован", ctx[0]["значение"]), i["ID"])


# ---- чистый объект в DOCX/XLSX и мутации ----

CLEAN = {
    "aosr": [  # номер, дата, работы, начало, окончание, материалы [(наименование, вид, №, с, по)], ИС, далее
        ("1", "« 10 » апреля 2026 г.", "Прокладка кабеля ВВГ 3х25 в траншее", "08.04.2026", "09.04.2026",
         [("Кабель ВВГ 3х25", "сертификат соответствия", "ABC-1", "01.01.2025", "31.12.2027"),
          ("Лента сигнальная ЛСЭ-150", "сертификат соответствия", "L-2", "01.01.2025", "31.12.2027")], "1", "Засыпка"),
        ("2", "« 12 » апреля 2026 г.", "Обратная засыпка траншеи", "11.04.2026", "11.04.2026", [], "1", "Благоустройство")],
    "certs": [("ABC-1", "01.01.2025", "31.12.2027", "Кабели силовые с медными жилами", ["ВВГ"]),
              ("L-2", "01.01.2025", "31.12.2027", "Ленты сигнальные", ["ЛСЭ-150"])],
    "project": ("77-26-ЭС", "ВВГ 3х25", "40", "ЛСЭ-150"),
    "estimate": [(1, "ГЭСНм08-02-141-01", "Прокладка кабеля ВВГ 3х25 в траншее", "м", 40)],
    "letter": None,  # (номер, дата, [строки решений])
}


def build(root, cfg):
    import docx, openpyxl
    root.mkdir(parents=True)
    for no, dt, work, a, b, mats, isno, nxt in cfg["aosr"]:
        d = docx.Document()
        for t in ("Объект капитального строительства: тестовый объект", "АКТ освидетельствования скрытых работ",
                  f"№ {no}", dt, "произвели осмотр работ, выполненных: ООО «Тест»",
                  f"1. К освидетельствованию предъявлены следующие работы: {work}",
                  f"2. Работы выполнены по проектной документации: шифр {cfg['project'][0]}, лист 2",
                  "3. При выполнении работ применены:",
                  "; ".join(f"{n} – {k} № {q}, срок действия {s}-{e}" for n, k, q, s, e in mats)
                  or "Строительные материалы не применялись",
                  f"4. Предъявлены документы, подтверждающие соответствие работ: Исполнительная схема № {isno}",
                  f"5. Даты: начала работ {a} окончания работ {b}",
                  "6. Работы выполнены в соответствии с: СП 76.13330.2016",
                  f"7. Разрешается производство последующих работ: {nxt}"):
            d.add_paragraph(t)
        d.save(root / f"АОСР_{no}.docx")
    for q, s, e, prod, marks in cfg["certs"]:
        d = docx.Document()
        for t in ("СЕРТИФИКАТ СООТВЕТСТВИЯ", f"№ {q}", f"Срок действия с {s} по {e}",
                  f"ПРОДУКЦИЯ: {prod}, марок: {', '.join(marks)}. Серийный выпуск.", "ИЗГОТОВИТЕЛЬ: ООО «Завод»"):
            d.add_paragraph(t)
        d.save(root / f"Серт_{q}.docx")
    code, cab, length, tape = cfg["project"]
    d = docx.Document()
    for t in (code, f"{code} Лист 2. План прокладки", f"Кабель {cab}, L={length} м", f"Лента сигнальная {tape} над кабелем"):
        d.add_paragraph(t)
    d.save(root / "РД.docx")
    d = docx.Document()
    for t in ("Исполнительная схема № 1", f"Кабель {cab} в траншее, L={length} м", f"Лента сигнальная {tape}"):
        d.add_paragraph(t)
    d.save(root / "ИС_1.docx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ЛОКАЛЬНЫЙ СМЕТНЫЙ РАСЧЁТ № 1"])
    ws.append(["№ п/п", "Обоснование", "Наименование работ и затрат", "Ед. изм.", "Количество"])
    for r in cfg["estimate"]:
        ws.append(list(r))
    wb.save(root / "Смета.xlsx")
    if cfg.get("letter"):
        no, dt, lines = cfg["letter"]
        d = docx.Document()
        for t in ("АО «Заказчик»", f"Исх. № {no} от {dt}", "О согласовании замены материалов", *lines):
            d.add_paragraph(t)
        d.save(root / "Письмо.docx")


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class M2_CleanAndMutations(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p1mvp2m_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cfg(self, cfg, name):
        from pto_reader.pipeline import run
        build(self.tmp / name / "объект", cfg)
        return run(self.tmp / name / "объект", self.tmp / name / "результат")

    def cfg(self, **kw):
        c = json.loads(json.dumps(CLEAN))
        c.update(kw)
        return c

    def test_clean_object_no_findings(self):
        r = self.run_cfg(self.cfg(), "чистый")
        self.assertEqual([(i["правило"], i["заголовок"]) for i in r["замечания"]], [])
        done = {x["проверка"] for x in r["журнал_проверок"] if x["итог"] == "соответствует"}
        for rule in ("XD_AOSR_ORDER", "XD_AOSR_DATE_END", "XD_QD_REF", "XD_QD_VALIDITY", "XD_MARK_RD",
                     "XD_EST_RD_QTY", "XD_PROJECT_CODE", "XD_IS_REF"):
            self.assertIn(rule, done)
        self.assertEqual(r["ядро"]["уровни_F"].get("F1", 0), 0, "родные DOCX/XLSX — F2")

    def test_estimate_quantity_mutation(self):
        c = self.cfg(estimate=[[1, "ГЭСНм08-02-141-01", "Прокладка кабеля ВВГ 3х25 в траншее", "м", 45]])
        r = self.run_cfg(c, "смета")
        self.assertEqual([i["правило"] for i in r["замечания"]], ["XD_EST_RD_QTY"])
        i = r["замечания"][0]
        self.assertEqual((i["класс"], i["аудитория"]), ("РАСХОЖДЕНИЕ", "внутреннее"))
        self.assertIn("НЕ доказательство нарушения объёмов", " ".join(i["примечания"]))

    def _tape(self, decision):
        c = self.cfg()
        c["aosr"][0][5][1] = ["Лента сигнальная ЛСЭ-300", "сертификат соответствия", "L-2", "01.01.2025", "31.12.2027"]
        c["certs"][1] = ["L-2", "01.01.2025", "31.12.2027", "Ленты сигнальные", ["ЛСЭ-150", "ЛСЭ-300"]]
        c["letter"] = ["5/26", "01.04.2026", [f"Замена ленты сигнальной ЛСЭ-150 на ЛСЭ-300 — {decision}."]]
        return self.run_cfg(c, decision.replace(" ", "_"))

    def test_tape_replacement_not_agreed(self):
        r = self._tape("не согласована")
        rules = sorted(i["правило"] for i in r["замечания"])
        self.assertEqual(rules, ["XD_MARK_RD"])
        notes = " ".join(r["замечания"][0]["примечания"])
        self.assertIn("НЕ согласована", notes)

    def test_tape_replacement_agreed_still_differs_from_rd(self):
        r = self._tape("согласовано")
        self.assertEqual([i["правило"] for i in r["замечания"]], ["XD_MARK_RD"])
        notes = " ".join(r["замечания"][0]["примечания"])
        self.assertNotIn("НЕ согласована", notes)
        self.assertIn("различие с РД остаётся", notes)

    def test_expired_certificate_is_question_only(self):
        c = self.cfg()
        c["aosr"][0][5][0] = ["Кабель ВВГ 3х25", "сертификат соответствия", "ABC-1", "01.01.2024", "31.03.2026"]
        c["certs"][0] = ["ABC-1", "01.01.2024", "31.03.2026", "Кабели силовые с медными жилами", ["ВВГ"]]
        r = self.run_cfg(c, "срок")
        self.assertEqual([(i["правило"], i["класс"]) for i in r["замечания"]], [("XD_QD_VALIDITY", "ВОПРОС")])
        self.assertIn("не вывод о несоответствии", " ".join(r["замечания"][0]["примечания"]))

    def test_aosr_order_and_date(self):
        c = self.cfg()
        c["aosr"][1][1] = "« 09 » апреля 2026 г."   # акт 2 раньше акта 1 и раньше окончания своих работ (11.04)
        r = self.run_cfg(c, "порядок")
        self.assertEqual(sorted(i["правило"] for i in r["замечания"]), ["XD_AOSR_DATE_END", "XD_AOSR_ORDER"])
        self.assertTrue(all(i["класс"] == "РАСХОЖДЕНИЕ" for i in r["замечания"]))

    def test_project_with_two_cables_is_not_collapsed(self):
        c = self.cfg()
        build(self.tmp / "два" / "объект", c)
        import docx
        d = docx.Document()
        for t in ("77-26-ЭС", "77-26-ЭС Лист 2. План", "Кабель ВВГ 3х25, L=40 м", "Кабель АВБбШв 4х120, L=85 м",
                  "Лента сигнальная ЛСЭ-150 над кабелем"):
            d.add_paragraph(t)
        d.save(self.tmp / "два" / "объект" / "РД.docx")
        from pto_reader.pipeline import run
        r = run(self.tmp / "два" / "объект", self.tmp / "два" / "результат")
        # кабель ВВГ 3х25 совпадает с одним из кабелей РД; смета сопоставлена по марке однозначно
        self.assertEqual([i["правило"] for i in r["замечания"]], [])
        self.assertTrue(any("совпадает с одним из значений РД" in x["пояснение"] for x in r["журнал_проверок"]))


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class M3_ReaderRules(unittest.TestCase):
    FI = {"файл": "f.pdf", "sha256": "0" * 64}

    def page(self, rows, method="текстовый_слой", conf=0.99):
        return {"page": 1, "method": method, "lines": [{"text": t, "bbox": [0, i * 10, 100, i * 10 + 8], "conf": conf,
                                                         "method": method, "idx": i} for i, t in enumerate(rows)]}

    def test_letter_negation_and_header(self):
        from pto_reader.extract import letter
        f = letter({"pages": [self.page(["Исх. № 12/26 от 05.04.2026", "О согласовании изменения трассы",
                                         "Изменение трассы — согласовано.",
                                         "Замена ленты сигнальной ЛСЭ-400 на ЛСЭ-300 — не согласована."])]}, self.FI)
        d = [x["value"] for x in f["решения"]]
        self.assertEqual([x["решение"] for x in d], ["согласовано", "не согласовано"])
        self.assertEqual((d[1]["замена_из"], d[1]["замена_на"]), ("ЛСЭ-400", "ЛСЭ-300"))

    def test_high_confidence_ocr_still_needs_check(self):
        from pto_reader.extract import qdoc
        f = qdoc({"pages": [self.page(["СЕРТИФИКАТ СООТВЕТСТВИЯ", "№ RU-1", "Срок действия с 01.01.2025 по 31.12.2027",
                                       "ПРОДУКЦИЯ: Кабели силовые"], method="ocr_tesseract_best", conf=0.99)]}, self.FI)
        for k in ("номер", "срок_с", "срок_по", "продукция"):
            self.assertTrue(f[k]["needs_visual"], k)

    def test_docx_table_cells_and_textbox_warning(self):
        import docx
        from pto_reader.pages import read_docx
        with tempfile.TemporaryDirectory() as t:
            d = docx.Document()
            tb = d.add_table(rows=2, cols=2)
            a = tb.cell(0, 0).merge(tb.cell(0, 1))
            a.text = "АКТ освидетельствования скрытых работ"
            tb.cell(1, 1).text = "№ 7"
            d.add_paragraph("после таблицы")
            p = Path(t) / "x.docx"
            d.save(p)
            pg = read_docx(p)[0]
        z = [(l["zone"], l["text"]) for l in pg["lines"]]
        self.assertEqual(z[0], ("таблица 1, строка 1, столбец 1–2", "АКТ освидетельствования скрытых работ"))
        self.assertIn(("таблица 1, строка 2, столбец 2", "№ 7"), z)
        self.assertEqual(z[-1][1], "после таблицы")

    def test_evaluator_categories(self):
        import sys
        sys.path.insert(0, str(H.ROOT / "tools"))
        from p1_eval import judge
        self.assertEqual(judge("RU C-1", {"value": "RU C-1"}), "верно")
        self.assertEqual(judge("RU C-1", {"value": "RUC-1"}), "верно_пробелы")
        self.assertEqual(judge("RU С-1", {"value": "RU C-1", "needs_visual": True}), "начертание_с_пометкой")
        self.assertEqual(judge("RU С-1", {"value": "RU C-1"}), "НАЧЕРТАНИЕ_БЕЗ_ПОМЕТКИ")

    def test_xdoc_ocr_number_rules(self):
        from pto_core.xdoc import ocr_only_diffs
        from pto_core.normalize import norm_code
        self.assertFalse(ocr_only_diffs(norm_code("ЕАЭС RU С-RU.ПБ01.В.00777/24"), norm_code("ЕАЭС RU C-RU.ПБо1.В.00778/24")))
        self.assertTrue(ocr_only_diffs(norm_code("ЕАЭС N RU Д-RU.АБ12.В.10001/25"),
                                       norm_code("ЕАЭС № RU [1-RU.AB12.B. 10001/25")))


if __name__ == "__main__":
    unittest.main()
