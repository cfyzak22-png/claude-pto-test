"""Independent regression tests for Claude PTO P1-MVP.1. No original files modified.
Run: PYTHONPATH=<extracted project> python -m unittest -v /mnt/data/test_p1_mvp1_independent.py
Or: PYTHONPATH=<extracted project> python /mnt/data/test_p1_mvp1_independent.py
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from pto_reader.extract import aosr, project, qdoc
from pto_reader.pages import read_docx
from tools.p1_eval import evaluate, judge

FI = {"файл": "контроль.pdf", "sha256": "a" * 64}


def make_page(number, rows, method="текстовый_слой"):
    return {
        "page": number,
        "method": method,
        "lines": [
            {"text": text, "page": number, "bbox": [0, i * 12, 550, i * 12 + 10],
             "method": method, "conf": 0.99 if method == "текстовый_слой" else 0.78}
            for i, text in enumerate(rows)
        ],
    }


class P1Independent(unittest.TestCase):
    def test_P1A01_ocr_product_is_not_automatically_trusted(self):
        """OCR can insert/delete words in product names: require visual check."""
        doc = {"pages": [make_page(1, [
            "СЕРТИФИКАТ СООТВЕТСТВИЯ", "№ ЕАЭС RU C-RU.123",
            "ПРОДУКЦИЯ: Кабели силовые с алюминиевыми жилами на напряжение _ 1 кВ",
            "ИЗГОТОВИТЕЛЬ: ООО Синт"], "ocr_tesseract_fast")]}
        got = qdoc(doc, FI)["продукция"]
        self.assertTrue(got["needs_visual"], "OCR-продукция ошибочно помечена как надежно прочитанная")

    def test_P1A02_second_material_must_quote_its_own_text(self):
        """Every material must cite the source line containing it, not first material's line."""
        doc = {"pages": [make_page(1, [
            "АКТ освидетельствования скрытых работ", "№ 3", "« 01 » мая 2026 г.",
            "3. При выполнении работ применены:",
            "Песок средний – сертификат соответствия № S-1, срок действия 01.01.2025-01.01.2028;",
            "Кабель ВБШв – сертификат соответствия № C-2, срок действия 01.01.2025-01.01.2028",
        ])]}
        got = aosr(doc, FI)["материалы"]
        self.assertEqual(len(got), 2, "Проверочный сценарий должен содержать два материала")
        for mat in got:
            v = mat["наименование"]
            self.assertIn(v["value"], v["quote"],
                          f"Марка материала {v['value']} имеет цитату от другого материала")

    def test_P1A03_project_conflicting_values_do_not_overwrite(self):
        """More than one cable and tape in a design is normal: no silent last-match selection."""
        doc = {"pages": [
            make_page(1, ["Кабель АВБбШв 4х120, L=85 м", "Лента сигнальная ЛСЭ-400"]),
            make_page(2, ["Кабель ВВГ 3х25, L=12 м", "Лента сигнальная ЛСЭ-300"]),
        ]}
        got = project(doc, FI)
        for k in ("кабель", "длина_м", "лента"):
            self.assertTrue(got[k].get("needs_visual") or got[k].get("value") is None
                            or isinstance(got[k].get("value"), list),
                            f"{k} silently overwritten with a single reliable value {got[k]}")

    def test_P1A04_folded_codes_cannot_be_passed_without_review(self):
        """Latin/Cyrillic lookalikes are material to certificate IDs and should not silently count as correct."""
        got = judge("ЕАЭС RU C-RU.РА01", {"value": "ЕАЭС RU С-RU.PA01", "needs_visual": False})
        self.assertNotEqual(got, "верно_начертание", "Evaluator accepted visually-confusable code without review flag")

    def test_P1A05_docx_tables_must_not_be_silently_ignored(self):
        """Some DOCX acts and certificates put almost all content in tables."""
        from docx import Document
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "table.docx"
            d = Document()
            tbl = d.add_table(rows=1, cols=1)
            tbl.cell(0, 0).text = "АКТ освидетельствования скрытых работ № 7"
            d.save(p)
            result = read_docx(p)
        all_text = " ".join(line["text"] for pg in result for line in pg["lines"])
        self.assertIn("АКТ освидетельствования", all_text,
                      "Content of DOCX table discarded with no warning")

    def test_P1A06_evaluator_reports_unscored_fields(self):
        """The 0-false metric should show its scope; extra output fields must be counted as not evaluated."""
        mk = {"логические_документы": [{
            "файл": "f.pdf", "страницы": [1, 1], "тип": "АОСР", "слой": "текстовый",
            "поля": {"номер": "1"}}], "неподдерживаемые": []}
        rr = {"документы": [{"файл": "f.pdf", "страницы": [1, 1], "тип": "АОСР",
                              "поля": {"номер": {"value": "1"}, "непроверенное_поле": {"value": "X"}}}],
              "проблемы": []}
        ev = evaluate(rr, mk)
        self.assertGreater(ev["итог"].get("неоценённых_полей", 0), 0,
                           "Evaluator claims 0 false while not reporting unexpected extracted values")

    def test_P1A07_positive_single_cable_read(self):
        doc = {"pages": [make_page(1, ["Кабель АВБбШв 4х120, L=85 м", "Лента сигнальная ЛСЭ-400"])]}
        got = project(doc, FI)
        self.assertEqual((got["кабель"]["value"], got["длина_м"]["value"], got["лента"]["value"]),
                         ("АВБбШв 4х120", "85", "ЛСЭ-400"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
