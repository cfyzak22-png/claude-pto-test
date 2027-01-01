"""P1-MVP: автоматическое чтение контрольного комплекта (синтетика, не реальный пилот).

Требует окружение читателя (pdfplumber, pypdfium2, openpyxl, python-docx; Tesseract для сканов) — запуск:
    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/run_tests_p1.py
В основном окружении (stdlib) тесты пропускаются."""
import importlib.util, json, unittest
import helpers as H

LIBS = all(importlib.util.find_spec(m) for m in ("pdfplumber", "pypdfium2", "openpyxl", "docx"))
CTRL = H.ROOT / "tests" / "data" / "p1_control"


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя — тесты P1 запускаются tools/run_tests_p1.py")
class R1_ControlSet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(H.ROOT / "tools"))
        from pto_reader.reader import read_object
        import p1_eval
        cls.read = read_object(CTRL / "object")
        cls.mk = json.loads((CTRL / "markup.json").read_text(encoding="utf-8"))
        cls.ev = p1_eval.evaluate(cls.read, cls.mk)

    def test_control_set_unchanged(self):
        import hashlib
        for rel, h in self.mk["файлы"].items():
            self.assertEqual(hashlib.sha256((CTRL / "object" / rel).read_bytes()).hexdigest(), h, rel)

    def test_documents_split_and_typed(self):
        t = self.ev["итог"]
        self.assertEqual((t["границы_верны"], t["вид_верен"], t["лишних_документов"]), (11, 11, 0))

    def test_no_false_readings(self):
        """Главный показатель: ни одного ошибочного значения, поданного как надёжное."""
        self.assertEqual(self.ev["итог"].get("ЛОЖНОЕ", 0), 0,
                         [v for v in self.ev["значения"] if v["оценка"] == "ЛОЖНОЕ"])

    def test_text_layer_docx_xlsx_fully_correct(self):
        for layer in ("текстовый", "docx", "xlsx"):
            self.assertEqual(set(self.ev["итог"]["по_слоям"][layer]), {"верно"}, layer)

    def test_ocr_identifiers_flagged_for_visual_check(self):
        for v in self.ev["значения"]:
            if v["слой"] == "скан" and v["поле"] in ("номер", "марки") and v["прочитано"] is not None:
                self.assertTrue(v["ВИЗ"], v)

    def test_provenance_of_every_value(self):
        for d in self.read["документы"]:
            for k, v in d["поля"].items():
                for x in (v if isinstance(v, list) else [v]):
                    if isinstance(x, dict) and "value" in x and x.get("value") is not None:
                        self.assertTrue(x["файл"] and len(x["sha256"]) == 64 and x["page"] and x["method"], (k, x))
                        self.assertIn("confidence", x)

    def test_page_of_values(self):
        n, m = self.ev["итог"]["страница_происхождения_верна"].split("/")
        self.assertEqual(n, m)

    def test_unsupported_reported_in_russian(self):
        p = [x for x in self.read["проблемы"] if x["вид"] == "неподдерживаемый формат"]
        self.assertEqual([x["файл"] for x in p], ["02_Проект/План_трассы.dwg"])
        self.assertIn("DWG", p[0]["сообщение"])


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class R2_Rules(unittest.TestCase):
    """Правила разделения и извлечения на заданных строках (без файлов)."""
    def page(self, n, texts, method="текстовый_слой", conf=0.99):
        return {"page": n, "method": method, "lines": [{"text": t, "bbox": [0, i * 10, 100, i * 10 + 8], "conf": conf,
                                                         "method": method} for i, t in enumerate(texts)]}

    def test_aosr_continuation_not_split_by_mentions(self):
        from pto_reader.segment import segment
        p1 = self.page(1, ["Объект: …", "АКТ освидетельствования скрытых работ", "№ 5", "« 01 » мая 2026 г."])
        p2 = self.page(2, ["произвели осмотр работ, выполненных: ООО", "3. При выполнении работ применены:",
                           "Песок – декларация о соответствии № X, срок действия 01.01.2025-01.01.2030",
                           "4. Предъявлены документы: Исполнительная схема № 1"])
        d = segment("f.pdf", [p1, p2])
        self.assertEqual([(x["тип"], x["страницы"]) for x in d], [("АОСР", [1, 2])])

    def test_unknown_page_is_not_guessed(self):
        from pto_reader.segment import segment
        d = segment("f.pdf", [self.page(1, ["Произвольный текст без признаков", "ещё строка"])])
        self.assertEqual(d[0]["тип"], None)

    def test_garbled_ocr_date_stays_undefined(self):
        from pto_reader.extract import qdoc
        doc = {"pages": [self.page(1, ["СЕРТИФИКАТ СООТВЕТСТВИЯ", "№ ЕАЭС RU С-RU.ПБ01.В.1/24",
                                       "Срок действия с 10.0 03. 2024 по 09. 03. 2026"], method="ocr_tesseract_best", conf=0.7)]}
        f = qdoc(doc, {"файл": "f.pdf", "sha256": "0" * 64})
        self.assertIsNone(f["срок_с"]["value"])
        self.assertIn("визуальная сверка", f["срок_с"]["why"])
        self.assertTrue(f["номер"]["needs_visual"])

    def test_materials_and_quality_refs(self):
        from pto_reader.extract import aosr
        doc = {"pages": [self.page(1, ["АКТ освидетельствования скрытых работ", "№ 7", "« 03 » июня 2026 г."]),
                         self.page(2, ["1. К освидетельствованию предъявлены следующие работы: Прокладка кабеля",
                                       "3. При выполнении работ применены:",
                                       "Кабель АВБбШв 4х95 – сертификат соответствия № ABC-1, срок действия 01.01.2024-31.12.2026",
                                       "4. Предъявлены документы, подтверждающие соответствие работ: ИС № 2",
                                       "5. Даты: начала работ 01.06.2026 окончания работ 02.06.2026",
                                       "7. Разрешается производство последующих работ: Засыпка"])]}
        f = aosr(doc, {"файл": "f.pdf", "sha256": "0" * 64})
        m = f["материалы"][0]
        self.assertEqual((m["наименование"]["value"], m["номер_документа"]["value"], m["срок_по"]["value"]),
                         ("Кабель АВБбШв 4х95", "ABC-1", "31.12.2026"))
        self.assertEqual((f["номер"]["value"], f["дата"]["value"], f["последующие_работы"]["value"]), ("7", "03.06.2026", "Засыпка"))
        self.assertFalse(m["номер_документа"]["needs_visual"], "текстовый слой — ВИЗ не требуется")


if __name__ == "__main__":
    unittest.main()
