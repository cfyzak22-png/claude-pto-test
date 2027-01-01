"""Контрольные тесты первопричин провала реального пилота №1.
Запустить из корня исходников: python -m unittest -v test_pilot1_reader_regressions.py
Тесты не изменяют документы, эталон и исходный код программы.
"""
import unittest
from pto_reader.segment import page_kind, segment
from pto_reader.extract import estimate


def page(lines):
    return {"page": 1, "method": "текстовый_слой",
            "lines": [{"text": line} for line in lines]}


class Pilot1ReaderRegressions(unittest.TestCase):
    def test_aosr_title_after_real_header(self):
        # В реальных АОСР блок реквизитов занимает много строк перед заголовком.
        lines = [f"Реквизит заказчика {i}" for i in range(35)] + ["АКТ освидетельствования скрытых работ", "№ 3", "02.10.2026"]
        self.assertEqual(page_kind(page(lines))[0], "АОСР")

    def test_certificate_title_after_logo(self):
        lines = [f"Шапка / логотип {i}" for i in range(9)] + ["СЕРТИФИКАТ СООТВЕТСТВИЯ", "№ РОСС RU.ТЕСТ.01АА00.00000"]
        self.assertEqual(page_kind(page(lines))[0], "сертификат")

    def test_real_project_code_three_digits(self):
        lines = ["123-45-ЭОМ", "Лист 7", "План наружной прокладки КЛ-0,4кВ"]
        self.assertEqual(page_kind(page(lines))[0], "РД")

    def test_estimate_filters_header_and_resource_rows(self):
        # Номер строки/ресурса 1 — не номер позиции ЛСР.
        lines = [
            {"page":1,"zone":"A1:E1","idx":0,"text":"1 | 2 | 3 | 4 | 5","cells":[("A1","1"),("B1","2"),("C1","3"),("D1","4"),("E1","5")]},
            {"page":1,"zone":"A2:E2","idx":1,"text":"1 | ОТ(ЗТ) | чел.-ч | 0,1 | 76,99","cells":[("A2","1"),("B2","ОТ(ЗТ)"),("C2","чел.-ч"),("D2","0,1"),("E2","76,99")]},
            {"page":1,"zone":"A3:E3","idx":2,"text":"111 | ГЭСН27-03-008-02 | Разборка покрытий | 100 м3 | 0,01","cells":[("A3","111"),("B3","ГЭСН27-03-008-02"),("C3","Разборка покрытий"),("D3","100 м3"),("E3","0,01")]}
        ]
        doc={"pages":[{"page":1,"lines":lines}]}
        got=estimate(doc,{"файл":"Смета ЭОМ.xlsx","sha256":"test"})["позиции"]
        self.assertEqual([x["номер"] for x in got], ["111"])

    def test_aosr_short_header_positive(self):
        self.assertEqual(page_kind(page(["АКТ освидетельствования скрытых работ", "№ 1"]))[0], "АОСР")


if __name__ == '__main__':
    unittest.main()
