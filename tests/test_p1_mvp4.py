"""P1-MVP.4: регрессия по первопричинам провала реального пилота № 1 — структура реальных форм (длинная шапка АОСР,
двухстрочный заголовок, пункты без пробела, даты словами, подписи граф; сертификат за логотипами и без заголовка;
шифр РД из трёх цифр; ИС в штампе; письмо с рукописными реквизитами; ЛСР со строками граф и ресурсов), честный итог,
изоляция сбоя документа, правило «наименование работ ↔ материал», запись PDF с потоком XRef, явная модель OCR.

Значения в тестах условные (не значения контрольной части пилота): проверяется структура, а не ответы."""
import os, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import openpyxl  # noqa: F401
    LIBS = True
except ImportError:
    LIBS = False


def page(n, texts, method="текстовый_слой", conf=0.99):
    return {"page": n, "method": method, "lines": [{"text": t, "bbox": [0, i * 10, 100, i * 10 + 8], "conf": conf,
                                                     "method": method, "idx": i, "page": n}
                                                    for i, t in enumerate(texts)]}


HEADER = ["Приказ Минстроя №344/пр", "Приложение № 3", "Объект капитального строительства: Ремонт здания склада",
          "по адресу: г. Город, ул. Улица, 1"] + [f"(реквизит лица {i}, ОГРН, ИНН, адрес)" for i in range(30)]
AOSR_P1 = HEADER + ["АКТ", "освидетельствования скрытых работ", "(наружные сети)", "№ 12 « 05 » марта 2025 г.",
                    "(дата составления акта)", "Представитель застройщика: Иванов И.И."]
AOSR_P2 = ["произвели осмотр работ, выполненных: ООО «Подрядчик»",
           "1.К освидетельствованию предъявлены следующие работы:", "Прокладка гофрированных ПП труб",
           "(наименование скрытых работ)",
           "2.Работы выполнены по проектной документации:", "шифр: 345-17-НВК, лист 3",
           "3.При выполнении работ применены:",
           "Труба ПВХ гофрированная Ø63мм – сертификат соответствия № РОСС RU.АА01.Б12345, срок действия",
           "01.01.2024-31.12.2026г.",
           "(наименования строительных материалов (изделий), реквизиты сертификатов,",
           "в случае если необходимо указывать более 5 документов, указывается ссылка на реестр)",
           "4.Предъявлены документы, подтверждающие соответствие работ предъявляемым к ним требованиям:",
           "Исполнительная схема № 4",
           "5.Даты: начала работ « 03 » » марта 2025 г.", "окончания работ « 04 » » марта 2025 г.",
           "6.Работы выполнены в соответствии с: СП 48.13330.2019",
           "7.Разрешается производство последующих работ:", "Засыпка траншеи",
           "Дополнительные сведения Отсутствуют"]


class S1_Segment(unittest.TestCase):
    def test_long_header_two_line_title_and_continuation(self):
        from pto_reader.segment import segment
        d = segment("ид.pdf", [page(1, AOSR_P1), page(2, AOSR_P2)])
        self.assertEqual([(x["тип"], x["страницы"]) for x in d], [("АОСР", [1, 2])])

    def test_mention_of_act_in_items_is_not_a_title(self):
        from pto_reader.segment import page_kind
        p = page(1, ["произвели осмотр работ", "4.Предъявлены документы:",
                     "Акт освидетельствования скрытых работ № 3 от 01.02.2025"])
        self.assertEqual(page_kind(p), ("АОСР", "продолжение"))

    def test_certificate_after_logos_and_by_form_sections(self):
        from pto_reader.segment import page_kind
        logo = page(1, ["№ 0001234", "СИСТЕМА ДОБРОВОЛЬНОЙ СЕРТИФИКАЦИИ", "«ЭКСПЕРТ»", "реестр систем",
                        "ФЕДЕРАЛЬНОЕ АГЕНТСТВО", "gp, СЕРТИФИ КАТ СООТВЕТСТВИЯ", "№ РОСС RU.АБ12.В00001"],
                    method="ocr_tesseract_best", conf=0.8)
        self.assertEqual(page_kind(logo)[0], "сертификат")
        nohead = page(1, ["Ne EASC RU C-RU.ХХ01.B.00001/24", "ОРГАН ПО СЕРТИФИКАЦИИ ООО «Орган»",
                          "ЗАЯВИТЕЛЬ ООО «Завод»", "ИЗГОТОВИТЕЛЬ ООО «Завод»", "ПРОДУКЦИЯ Трубы",
                          "СООТВЕТСТВУЕТ ТРЕБОВАНИЯМ ТР ТС 004/2011", "СРОК ДЕЙСТВИЯ С 01.01.2024"],
                      method="ocr_tesseract_best", conf=0.8)
        self.assertEqual(page_kind(nohead)[0], "сертификат")

    def test_info_letter_is_not_quality_doc(self):
        from pto_reader.segment import segment
        p1 = page(1, ["Орган по сертификации продукции ООО «Орган»", "Исх . М от 01.02.2022 года",
                      "ИНФОРМАЦИОННОЕ ПИСЬМО", "На Ваш запрос сообщаем: продукция не подлежит сертификации"])
        p2 = page(2, ["перечень продукции, коды ТН ВЭД"])
        d = segment("ид.pdf", [p1, p2])
        self.assertEqual([(x["тип"], x["страницы"]) for x in d], [("письмо", [1, 2])])

    def test_project_three_digit_code_and_sheets_without_code(self):
        from pto_reader.segment import segment
        pages = [page(1, ["Заказчик: ГБУ", "Рабочая документация", "345-17-НВК"]),
                 page(2, ["Общие данные", "345-17-НВК", "Лист 1"]),
                 page(3, ["План сетей", "Лист 2 (штамп не прочитан)"]),
                 page(4, ["Спецификация", "345-17-НВК", "Лист 3"])]
        d = segment("рд.pdf", pages)
        self.assertEqual([(x["тип"], x["страницы"]) for x in d], [("РД", [1, 4])])

    def test_scheme_title_in_stamp(self):
        from pto_reader.segment import page_kind
        p = page(1, ["Изм. Кол.уч. Лист №док. Подпись Дата", "Составил Петров 03.25 Стадия Лист Листов",
                     "План сетей", "1. Все размеры в метрах.", "Исполнительная схема №4."])
        self.assertEqual(page_kind(p)[0], "исполнительная схема")

    def test_scanned_letter_with_handwritten_requisites(self):
        from pto_reader.segment import segment
        from pto_reader.extract import letter
        p1 = page(1, ["Государственное учреждение", "Почтовый адрес: …", "исходнций 1 НН № у (9) р",
                      "В ответ на №", "Уважаемый Иван Иванович!",
                      "В ответ на Ваше письмо исх. № 55/25 от 10.02.2025 сообщаем следующее.",
                      "1. Замена трубы — согласовано."], method="ocr_tesseract_best", conf=0.8)
        p2 = page(2, ["Просим учесть изложенное.", "Заместитель главного врача", "Исп. Петров"],
                  method="ocr_tesseract_best", conf=0.8)
        d = segment("письмо.pdf", [p1, p2])
        self.assertEqual([(x["тип"], x["страницы"]) for x in d], [("письмо", [1, 2])])
        f = letter(d[0], {"файл": "письмо.pdf", "sha256": "0" * 64})
        self.assertNotIn("номер", f, "номер письма, на которое дан ответ, не является номером этого письма")
        self.assertEqual(len(f["решения"]), 1)

    def test_unreadable_page_is_not_guessed(self):
        from pto_reader.segment import segment
        d = segment("ид.pdf", [page(1, [], method="ocr_tesseract_best")])
        self.assertIsNone(d[0]["тип"])
        self.assertIn("не прочитан", d[0]["признак"])


class S2_Extract(unittest.TestCase):
    def test_aosr_real_form_fields(self):
        from pto_reader.segment import segment
        from pto_reader.extract import aosr
        d = segment("ид.pdf", [page(1, AOSR_P1), page(2, AOSR_P2)])[0]
        f = aosr(d, {"файл": "ид.pdf", "sha256": "0" * 64})
        self.assertEqual((f["номер"]["value"], f["дата"]["value"]), ("12", "05.03.2025"))
        self.assertEqual(f["работы"]["value"], "Прокладка гофрированных ПП труб")
        self.assertEqual(f["шифр_проекта"]["value"], "345-17-НВК")
        self.assertEqual((f["начало"]["value"], f["окончание"]["value"]), ("03.03.2025", "04.03.2025"))
        self.assertEqual(f["последующие_работы"]["value"], "Засыпка траншеи")
        m = f["материалы"]
        self.assertEqual(len(m), 1, "подпись графы формы не становится материалом")
        self.assertEqual(m[0]["номер_документа"]["value"], "РОСС RU.АА01.Б12345")
        self.assertEqual(f["объект"]["value"], "Ремонт здания склада")

    def test_word_dates_with_double_quote_parse_in_core(self):
        from pto_core.util import parse_date
        import datetime
        self.assertEqual(parse_date("« 03 » » марта 2025")[0], datetime.date(2025, 3, 3))

    def test_declaration_number_at_bottom(self):
        from pto_reader.extract import qdoc
        doc = {"pages": [page(1, ["ЕВРАЗИЙСКИЙ ЭКОНОМИЧЕСКИЙ СОЮЗ", "ДЕКЛАРАЦИЯ О СООТВЕТСТВИИ",
                                  "Заявитель: ООО «Карьер»", "заявляет, что Щебень", "…",
                                  "Регистрационный номер декларации о соответствии: ЕАЭС N RU Д-RU.ХХ01.В.00001/24"],
                              method="ocr_tesseract_best", conf=0.8)]}
        f = qdoc(doc, {"файл": "д.pdf", "sha256": "0" * 64})
        self.assertEqual(f["номер"]["value"], "ЕАЭС N RU Д-RU.ХХ01.В.00001/24")
        self.assertTrue(f["номер"]["needs_visual"])

    def test_project_code_and_bare_tape_mark(self):
        from pto_reader.extract import project
        doc = {"pages": [page(1, ["Рабочая документация 345-17-НВК"]),
                         page(2, ["Разрез 1-1", "Грунт ЛСЭ-150 Песок ЛСЭ-150", "345-17-НВК Лист 3"])]}
        f = project(doc, {"файл": "рд.pdf", "sha256": "0" * 64})
        self.assertEqual(f["шифр"]["value"], "345-17-НВК")
        self.assertEqual(f["лента"]["value"], "ЛСЭ-150")


@unittest.skipUnless(LIBS, "нет openpyxl")
class S3_Estimate(unittest.TestCase):
    def rows(self, data):
        return {"pages": [{"page": 1, "lines": [
            {"text": " | ".join(str(v) for _, v in cells), "cells": cells, "zone": f"строка {i}", "idx": i}
            for i, cells in enumerate(data)]}]}

    def test_lsr_header_resources_missing_unit_duplicates(self):
        from pto_reader.extract import estimate
        data = [[("A1", "№ п/п"), ("B1", "Обоснование"), ("C1", "Наименование работ и затрат"),
                 ("H1", "Единица измерения"), ("I1", "Количество")],
                [("A2", "1"), ("B2", "2"), ("C2", "3"), ("H2", "4"), ("I2", "5")],
                [("A3", "1"), ("B3", "ГЭСН01-01-001-01"), ("C3", "Разработка грунта"), ("H3", "1000 м3"), ("I3", "0,1")],
                [("B4", "1"), ("C4", "ОТ(ЗТ)"), ("H4", "чел.-ч"), ("K4", "1,2")],
                [("B5", "1-100-30"), ("C5", "Средний разряд работы"), ("H5", "чел.-ч"), ("I5", "1")],
                [("A6", "1.1"), ("B6", "421/пр_2020_п.75"), ("C6", "Вспомогательные"), ("H6", "%"), ("I6", "2")],
                [("A7", "2"), ("B7", "ТЦ_24.3_78_77"), ("C7", "Щит монтажный"), ("I7", "1")],
                [("A8", "3"), ("B8", "02-15-1-01-0063"), ("C8", "Перевозка грузов"), ("H8", "т"), ("I8", "5")],
                [("A9", "2"), ("B9", "ФСБЦ-01.7.06.08-0012"), ("C9", "Лента сигнальная"), ("H9", "шт"), ("I9", "2")]]
        r = estimate(self.rows(data), {"файл": "с.xlsx", "sha256": "0" * 64})
        self.assertEqual([x["номер"] for x in r["позиции"]], ["1", "2", "3", "2"],
                         "строки граф и ресурсов отброшены; повтор номера 2 сохранён (не объединяется)")
        self.assertEqual(r["позиции"][1]["ед"], "", "позиция без единицы измерения не теряется")

    def test_unknown_table_gives_no_positions(self):
        from pto_reader.extract import estimate
        data = [[("A1", "Ведомость"), ("B1", "что-то")], [("A2", "1"), ("B2", "2"), ("C2", "3"), ("D2", "4"), ("E2", "5")]]
        self.assertEqual(estimate(self.rows(data), {"файл": "с.xlsx", "sha256": "0" * 64})["позиции"], [])


class S4_Honesty(unittest.TestCase):
    def res(self, done, skipped):
        journal = [{"проверка": "XD_AOSR_ORDER", "итог": "соответствует", "документы": ["А"]}] * done + \
                  [{"проверка": "XD_AOSR_ORDER", "итог": "не проверено", "документы": ["А"]}] * skipped
        return {"чтение": {"файлов": 1, "документов": 1, "проблемы": []},
                "проверки": {"проверок": done + skipped, "не_проверено": skipped}, "журнал_проверок": journal}

    def test_no_checks_never_says_no_remarks(self):
        from pto_reader.report import final_line
        t = final_line([], self.res(0, 13))
        self.assertIn("ПРОВЕРКА НЕ ВЫПОЛНЕНА", t)
        self.assertNotIn("Замечаний не выявлено", t)

    def test_partial_check_is_qualified(self):
        from pto_reader.report import final_line, coverage_lines
        t = final_line([], self.res(3, 2))
        self.assertIn("ЧАСТИЧНО", t)
        self.assertIn("По выполненным проверкам", t)
        self.assertIn("выполнено: 3 из 5", " ".join(coverage_lines(self.res(3, 2))))

    def test_failure_of_one_document_does_not_stop_others(self):
        import tempfile
        from pto_reader import pipeline as PL
        docs = [{"файл": "с.xlsx", "страницы": [1, 1], "тип": "смета", "поля": {"позиции": [{}]}},
                {"файл": "п.pdf", "страницы": [1, 1], "тип": "письмо", "поля": {}}]
        read = {"файлы": [], "документы": docs, "проблемы": [], "_страницы": {}}
        saved = PL.FACTS["смета"]

        def boom(P, d, lin):
            P.facts.append({"key": "частичный"})
            raise ValueError("повтор ключа факта")
        PL.FACTS["смета"] = boom
        try:
            with tempfile.TemporaryDirectory() as t:
                P = PL.Plan(read, t).build()
        finally:
            PL.FACTS["смета"] = saved
        self.assertIn("повтор ключа", docs[0]["не_обработан"])
        self.assertEqual(P.facts, [], "частично созданные факты сбойного документа откатываются")
        self.assertEqual(len(P.documents), 2, "остальные документы обрабатываются")
        self.assertTrue(any("Смета не обработана" in p["сообщение"] for p in read["проблемы"]))

    def test_file_status_unrecognized_is_not_clean(self):
        from pto_reader.review import _file_status, F_UNCHECKED, F_PARTIAL, F_CLEAN
        none = {"документов": 3, "опознано": 0, "не_обработано": 0, "проверок_выполнено": 0, "проверок_не_выполнено": 0}
        part = {"документов": 3, "опознано": 2, "не_обработано": 0, "проверок_выполнено": 4, "проверок_не_выполнено": 0}
        full = {"документов": 3, "опознано": 3, "не_обработано": 0, "проверок_выполнено": 4, "проверок_не_выполнено": 0}
        self.assertEqual(_file_status("f", [], [], none)[0], F_UNCHECKED)
        self.assertEqual(_file_status("f", [], [], part)[0], F_PARTIAL)
        self.assertEqual(_file_status("f", [], [], full)[0], F_CLEAN)


class S5_Rules(unittest.TestCase):
    def test_material_family(self):
        from pto_core.xdoc import material_family, product_of
        self.assertEqual(material_family("Прокладка гофрированных ПП труб"), {"ПП"})
        self.assertEqual(material_family("Труба полиэтиленовая ПЭ100"), {"ПЭ"})
        self.assertEqual(material_family("Труба ПНД"), material_family("труба полиэтиленовая"))
        self.assertEqual(product_of("Укладка трубопровода"), "труба")
        self.assertIsNone(product_of("Кабель силовой"))

    def test_work_material_question_only(self):
        from pto_core import xdoc as XD
        self.assertEqual(XD.CEILING["XD_WORK_MAT"], "ВОПРОС")

        class C:
            def __init__(s):
                s.docs, s.log = {}, []

            def ok(s, *a):
                s.log.append(("ok",) + a)

            def skip(s, *a):
                s.log.append(("skip",) + a)

            def issue(s, rule, roles, *a, **k):
                s.log.append(("issue", rule, roles))

        def fact(v):
            return {"value_raw": v, "flags_json": "[]"}
        c = C()
        c.docs = {"А1": {"lineage": "А1", "type": "АОСР", "f": {
                      "п1.работы": fact("Прокладка гофрированных ПП труб"),
                      "п3.материал1.наименование": fact("Труба ПВХ гофрированная")}},
                  "А2": {"lineage": "А2", "type": "АОСР", "f": {
                      "п1.работы": fact("Прокладка кабеля в ПП трубе"),
                      "п3.материал1.наименование": fact("Кабель силовой")}},
                  "А3": {"lineage": "А3", "type": "АОСР", "f": {
                      "п1.работы": fact("Прокладка полипропиленовых труб"),
                      "п3.материал1.наименование": fact("Труба ПП гофрированная")}}}
        XD.check_work_material(c)
        kinds = sorted((x[0], (x[1] if x[0] == "issue" else x[2][0])) for x in c.log)
        self.assertEqual([k for k, _ in kinds], ["issue", "ok"], "акт без труб в п. 3 — правило не применяется")

    def test_absence_not_claimed_while_quality_docs_unread(self):
        from pto_core import xdoc as XD

        class C:
            def __init__(s):
                s.log = []

            def ok(s, *a):
                s.log.append("ok")

            def skip(s, *a):
                s.log.append("skip")

            def issue(s, rule, *a, **k):
                s.log.append("issue:" + rule)

        def fact(v, ocr=False):
            return {"value_raw": v, "flags_json": '["LOW_QUALITY"]' if ocr else "[]"}
        c = C()
        c.docs = {"А": {"lineage": "А", "type": "АОСР", "f": {
                      "п3.материал1.наименование": fact("Лента сигнальная"),
                      "п3.материал1.номер_документа": fact("РОСС RU.АА01.Б12345")}},
                  "С": {"lineage": "С", "type": "сертификат", "f": {
                      "номер": fact("POCC RU.AA0I.B%2#45 мусор OCR", ocr=True),
                      "продукция": fact("Ленты полиэтиленовые", ocr=True)}}}
        XD.check_quality(c)
        self.assertNotIn("issue:XD_QD_REF", c.log)


class S6_PdfAndOcr(unittest.TestCase):
    def test_xref_stream_tail_gets_endobj_only_in_appended_part(self):
        import tempfile
        from pto_reader.review import _close_xref_stream
        with tempfile.TemporaryDirectory() as t:
            src, dst = Path(t) / "a.pdf", Path(t) / "b.pdf"
            orig = b"%PDF-1.7\n1 0 obj<<>>stream\nX\nendstream\nstartxref\n9\n%%EOF\n"
            src.write_bytes(orig)
            dst.write_bytes(orig + b"5 0 obj<</Type /XRef>>\nstream\nY\nendstream\nstartxref\n50\n%%EOF\n")
            _close_xref_stream(src, dst)
            b = dst.read_bytes()
            self.assertTrue(b.startswith(orig), "байты оригинала не изменяются")
            self.assertIn(b"endstream\nendobj\nstartxref\n50", b[len(orig):])

    def test_ocr_model_choice_is_explicit(self):
        from pto_reader import pages as PG
        old = os.environ.get("PTO_OCR_MODEL")
        try:
            os.environ["PTO_OCR_MODEL"] = "fast"
            c = PG.ocr_choice()
            self.assertEqual((c["модели"], c["запрошено"]), ("fast", "fast"))
            self.assertIn("явно", c["причина"])
            os.environ.pop("PTO_OCR_MODEL")
            saved = PG._best_dirs
            PG._best_dirs = lambda: [Path("Z:/нет/такой/папки")]
            try:
                c = PG.ocr_choice()
            finally:
                PG._best_dirs = saved
            self.assertEqual((c["модели"], c["запрошено"]), ("fast", "best"))
            self.assertIn("недоступна", c["причина"], "замена best на fast не бывает молчаливой")
            self.assertNotIn("claude", c["причина"].lower(), "во внешнем тексте нет названий программ")
            self.assertNotIn(":/", c["причина"].replace("\\", "/"), "во внешнем тексте нет путей")
            self.assertIn("Z:", c["диагностика"].replace("\\", "/"), "пути — во внутренней диагностике")
        finally:
            if old is None:
                os.environ.pop("PTO_OCR_MODEL", None)
            else:
                os.environ["PTO_OCR_MODEL"] = old


if __name__ == "__main__":
    unittest.main()
