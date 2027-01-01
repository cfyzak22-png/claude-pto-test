"""P1-MVP.2, доработка заключения: простое представление для инженера и подрядчика (окружение читателя).

R1 — на контрольном комплекте: все исходные ID сохранены; группировка по причине; доказательства не потеряны
(технические листы и JSON); раздельные статусы; Word, Excel и Markdown выдают одни и те же выводы; в основном
тексте нет служебных обозначений; название объекта из реквизитов.
R2 — правила группировки на заданных сигналах: независимые ошибки не объединяются, порядок номеров АОСР сам по
себе не подтверждённое замечание, охват марки документом качества поглощается только при той же замене."""
import importlib.util, json, re, shutil, tempfile, unittest
from pathlib import Path
import helpers as H

LIBS = all(importlib.util.find_spec(m) for m in ("pdfplumber", "pypdfium2", "openpyxl", "docx"))
CTRL = H.ROOT / "tests" / "data" / "p1_control"


def _docx_text(path):
    import docx
    d = docx.Document(path)
    return "\n".join(p.text for p in d.paragraphs), d


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class R1_ControlReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pto_reader.pipeline import run
        cls.tmp = Path(tempfile.mkdtemp(prefix="p1rep_"))
        cls.res = run(CTRL / "object", cls.tmp / "результат")
        cls.issues, cls.groups = cls.res["замечания"], cls.res["пункты_заключения"]
        cls.word, cls.doc = _docx_text(cls.res["отчёты"]["word"])
        import openpyxl
        cls.wb = openpyxl.load_workbook(cls.res["отчёты"]["excel"], read_only=True)
        cls.md = Path(cls.res["отчёты"]["markdown"]).read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.wb.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def rows(self, sheet):
        return [r for r in self.wb[sheet].iter_rows(values_only=True)]

    def test_all_ids_preserved_once(self):
        ids = [x for g in self.groups for x in g["ID"] + g["связанные_ID"]]
        self.assertEqual(sorted(ids), sorted(i["ID"] for i in self.issues))
        self.assertEqual(len(ids), len(set(ids)))
        for i in self.issues:
            self.assertIn(i["ID"], self.word)
            self.assertIn(i["ID"], " ".join(str(r[6]) for r in self.rows("Замечания")[1:]))

    def test_grouping_by_cause(self):
        rule = {i["ID"]: i["правило"] for i in self.issues}
        sig = sorted(tuple(sorted(rule[x] for x in g["ID"])) + tuple(sorted("+" + rule[x] for x in g["связанные_ID"]))
                     for g in self.groups)
        self.assertEqual(sig, sorted([("XD_AOSR_DATE_END", "XD_AOSR_ORDER"), ("XD_MARK_RD", "XD_MARK_RD", "+XD_QD_COVER"),
                                      ("XD_QD_REF",), ("XD_QD_VALIDITY",), ("XD_EST_RD_QTY",)]))
        mark = next(g for g in self.groups if g["связанные_ID"])
        self.assertIn("АОСР № 3", mark["суть"])
        self.assertIn("исполнительная схема № 1", mark["суть"])
        self.assertTrue(mark["связанное"] and "не является отдельным недостатком" in mark["связанное"][0])

    def test_separate_statuses(self):
        st = {tuple(sorted({i["правило"] for i in self.issues if i["ID"] in g["ID"]})): g["статус"] for g in self.groups}
        self.assertEqual(st[("XD_EST_RD_QTY",)], "Внутренний вопрос")
        self.assertEqual(st[("XD_QD_VALIDITY",)], "Требует уточнения")
        self.assertEqual(st[("XD_QD_REF",)], "Требует уточнения")
        self.assertEqual(st[("XD_MARK_RD",)], "Подтверждено")
        heads = [p.text for p in self.doc.paragraphs if p.style.name.startswith("Heading 1")]
        self.assertEqual(heads[:3], ["Замечания подрядчику", "Вопросы для уточнения", "Внутренние вопросы инженера"])
        val = next(g for g in self.groups if "Срок" in g["тема"])
        self.assertIn("не доказывает несоответствие", val["суть"])
        est = next(g for g in self.groups if g["статус"] == "Внутренний вопрос")
        self.assertIn("не доказательство объёма выполненных работ", est["суть"])
        dt = next(g for g in self.groups if g["тема"].startswith("Дата"))
        self.assertIn("не считать нарушением", dt["что_сделать"])

    def test_evidence_not_lost(self):
        import openpyxl   # технические листы — во внутреннем Техническое_приложение.xlsx
        tw = openpyxl.load_workbook(self.res["отчёты"]["приложение_excel"], read_only=True)
        ev = list(tw["Доказательства"].iter_rows(values_only=True))[1:]
        sig = list(tw["Сигналы системы"].iter_rows(values_only=True))[1:]
        tw.close()
        self.assertEqual(len(ev), sum(len(i["источники"]) + len(i["контекст"]) for i in self.issues))
        self.assertEqual({r[0] for r in sig}, {i["ID"] for i in self.issues})
        self.assertTrue(all(len(r[4]) == 64 and r[10] for r in ev))
        js = json.loads(Path(self.res["отчёты"]["word"]).parent.joinpath("Результат_проверки.json").read_text(encoding="utf-8"))
        self.assertEqual({i["ID"] for i in js["замечания"]}, {i["ID"] for i in self.issues})
        self.assertTrue(all(s["sha256"] and s["цитата"] for i in js["замечания"] for s in i["источники"]))
        tech = Path(self.res["отчёты"]["приложение"]).read_text(encoding="utf-8")
        for i in self.issues:
            self.assertIn(f"## {i['ID']}", tech)

    def test_word_excel_markdown_same_conclusions(self):
        main = self.rows("Замечания")
        self.assertEqual(list(main[0]), ["№", "Кому", "Суть вопроса", "Где проверить", "Что сделать", "Статус", "ID системы"])
        self.assertEqual(len(main) - 1, len(self.groups))
        h2 = [p.text for p in self.doc.paragraphs if p.style.name.startswith("Heading 2")]
        self.assertEqual(len(h2), len(self.groups))
        for r, g in zip(main[1:], self.groups):
            self.assertEqual((r[0], r[2], r[3], r[4], r[5]), (g["№"], g["суть"], g["где"], g["что_сделать"], g["статус"]))
            for txt in (self.word, self.md):
                for v in (g["суть"], g["где"], g["что_сделать"], f"{g['№']}. {g['тема']}"):
                    self.assertIn(v, txt)

    def test_main_text_is_clean_and_short(self):
        for bad in ("F1", "F2", "SHA", "XD_", "object", "текстовый_слой", "Сертификат [", ".pdf с."):
            self.assertNotIn(bad, self.word, bad)
            self.assertNotIn(bad, self.md.split("Доказательства —")[0], bad)
        self.assertEqual(len(self.doc.tables), 0, "в основном заключении нет таблиц доказательств")
        self.assertLess(len(self.word), 7000)
        main = " ".join(str(c) for r in self.rows("Замечания") for c in r)
        for bad in ("F1", "F2", "SHA", "XD_"):
            self.assertNotIn(bad, main)

    def test_object_name_from_requisites(self):
        name = "Строительство КЛ-0,4 кВ к зданию насосной станции № 2 (синтетический объект)"
        self.assertEqual(self.res["название_объекта"]["значение"], name)
        self.assertEqual([p.text for p in self.doc.paragraphs if p.style.name == "Subtitle"], [name])


def S(code, doc, field, value, page=1, file="f.pdf", check=False):
    return {"роль_код": code, "документ": doc, "файл": file, "стр_файла": page, "поле": field, "значение": value,
            "зона": f"с.{page} стр.1 | {field}", "требует_сверки": check, "цитата": value}


def I(id_, rule, cls, srcs, aud="подрядчик", title="", ctx=()):
    return {"ID": id_, "правило": rule, "класс": cls, "аудитория": aud, "источники": srcs, "контекст": list(ctx),
            "заголовок": title, "действие": "", "вопрос": ""}


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class R2_GroupingRules(unittest.TestCase):
    def test_independent_date_errors_not_merged(self):
        from pto_reader.report import build_groups
        a3, a5 = "АОСР № 3 [f.pdf с.1]", "АОСР № 5 [f.pdf с.5]"
        g = build_groups([I("X-1", "XD_AOSR_DATE_END", "РАСХОЖДЕНИЕ", [S("date", a3, "дата", "01.04.2026"),
                                                                      S("end", a3, "п5.окончание", "02.04.2026")]),
                          I("X-2", "XD_AOSR_DATE_END", "РАСХОЖДЕНИЕ", [S("date", a5, "дата", "01.05.2026", 5),
                                                                      S("end", a5, "п5.окончание", "03.05.2026", 5)])])
        self.assertEqual([x["ID"] for x in g], [["X-1"], ["X-2"]])

    def test_order_alone_is_not_confirmed(self):
        from pto_reader.report import build_groups
        a2, a3 = "АОСР № 2 [f.pdf с.1]", "АОСР № 3 [f.pdf с.3]"
        g = build_groups([I("X-1", "XD_AOSR_ORDER", "РАСХОЖДЕНИЕ", [S("a_date", a2, "дата", "16.04.2026"),
                                                                   S("b_date", a3, "дата", "15.04.2026", 3)])])
        self.assertEqual(g[0]["статус"], "Требует уточнения")
        self.assertIn("не считать нарушением", g[0]["что_сделать"])

    def test_different_replacements_not_merged_and_cover_kept(self):
        from pto_reader.report import build_groups
        rd, a = "РД [p.pdf с.1]", "АОСР № 1 [f.pdf с.1]"
        g = build_groups([
            I("X-1", "XD_MARK_RD", "РАСХОЖДЕНИЕ", [S("id_mark", a, "п3.материал1.марка", "ЛСЭ-300"),
                                                   S("rd_mark", rd, "лента1.марка", "ЛСЭ-400", file="p.pdf")]),
            I("X-2", "XD_MARK_RD", "РАСХОЖДЕНИЕ", [S("id_mark", a, "п3.материал2.марка", "ВВГ 3х25"),
                                                   S("rd_mark", rd, "кабель1.марка", "ВВГ 3х35", file="p.pdf")]),
            I("X-3", "XD_QD_COVER", "ВОПРОС", [S("mark", rd, "кабель2.марка", "АВВГ 4х50", file="p.pdf")],
              title="Сертификат [f.pdf с.2] распространяется на марки ВВГ — проектная марка «АВВГ 4х50» им не охвачена")])
        self.assertEqual(sorted((x["ID"], x["связанные_ID"]) for x in g),
                         [(["X-1"], []), (["X-2"], []), (["X-3"], [])])
        self.assertNotIn("[f.pdf", next(x for x in g if x["ID"] == ["X-3"])["суть"])

    def test_internal_status_and_ocr_flag(self):
        from pto_reader.report import build_groups
        g = build_groups([I("X-1", "XD_EST_RD_QTY", "РАСХОЖДЕНИЕ",
                            [S("est_qty", "Смета [s.xlsx с.1]", "позиция1.количество", "90", file="s.xlsx"),
                             S("rd_qty", "РД [p.pdf с.1]", "кабель1.длина", "85", file="p.pdf"),
                             S("est_name", "Смета [s.xlsx с.1]", "позиция1.наименование", "Прокладка", file="s.xlsx")],
                            aud="внутреннее")])
        self.assertEqual((g[0]["статус"], g[0]["кому"]), ("Внутренний вопрос", "Внутренний вопрос"))
        self.assertNotIn("стр.", g[0]["где"].split(";")[0], "у XLSX нет страниц")

    def test_object_name_undefined(self):
        from pto_reader.pipeline import object_name
        self.assertEqual(object_name({"документы": []})["значение"], "Название объекта не определено")
        docs = [{"тип": "АОСР", "файл": "a", "поля": {"объект": {"value": n, "page": 1, "quote": n}}} for n in ("А", "Б")]
        r = object_name({"документы": docs})
        self.assertEqual(r["значение"], "Название объекта не определено")
        self.assertIn("разные названия", r["причина"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class R3_TwoProjectsAndLayout(unittest.TestCase):
    """Два независимых проекта с одинаковыми обозначениями марок (сквозной прогон); статус OCR; переносы Word; окно."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p1rep3_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _two_projects(self, code_b_in_act):
        from test_p1_mvp2 import CLEAN, build
        def cfg(code, nums, dates):
            c = json.loads(json.dumps(CLEAN))
            c["project"] = [code, "ВВГ 3х25", "40", "ЛСЭ-400"]
            c["certs"][1] = ["L-2", "01.01.2025", "31.12.2027", "Ленты сигнальные", ["ЛСЭ-300"]]
            for a, n, (dt, s_, e_) in zip(c["aosr"], nums, dates):
                a[0], a[1], a[3], a[4] = n, dt, s_, e_
            c["aosr"][0][5][1] = ["Лента сигнальная ЛСЭ-300", "сертификат соответствия", "L-2", "01.01.2025", "31.12.2027"]
            return c
        a, b = self.tmp / "A", self.tmp / "B"
        build(a, cfg("01-26-ЭОМ", ["1", "2"], [("« 10 » апреля 2026 г.", "08.04.2026", "09.04.2026"),
                                               ("« 12 » апреля 2026 г.", "11.04.2026", "11.04.2026")]))
        build(b, cfg(code_b_in_act, ["3", "4"], [("« 16 » апреля 2026 г.", "14.04.2026", "15.04.2026"),
                                                 ("« 18 » апреля 2026 г.", "17.04.2026", "17.04.2026")]))
        import docx
        d = docx.Document()
        for t in ("02-26-ЭОМ", "02-26-ЭОМ Лист 2. План участка Б", "Кабель ВВГ 3х25, L=40 м",
                  "Лента сигнальная ЛСЭ-400 над кабелем"):
            d.add_paragraph(t)
        d.save(a / "РД_Б.docx")
        for f in ("АОСР_3.docx", "АОСР_4.docx"):
            shutil.copy2(b / f, a / f)
        from pto_reader.pipeline import run
        return run(a, self.tmp / "результат")

    def test_two_projects_same_marks_two_items(self):
        r = self._two_projects("02-26-ЭОМ")
        marks = [g for g in r["пункты_заключения"] if g["тема"].startswith("Марка")]
        self.assertEqual(len(marks), 2, [(g["тема"], g["где"]) for g in r["пункты_заключения"]])
        self.assertTrue(any("РД.docx" in g["где"] and "АОСР № 1" in g["где"] for g in marks))
        self.assertTrue(any("РД_Б.docx" in g["где"] and "АОСР № 3" in g["где"] for g in marks))
        self.assertFalse(any("РД.docx" in g["где"] and "АОСР № 3" in g["где"] for g in marks))
        ids = [x for g in r["пункты_заключения"] for x in g["ID"] + g["связанные_ID"]]
        self.assertEqual(sorted(ids), sorted(i["ID"] for i in r["замечания"]))
        for g in marks:   # сертификат на применённую ЛСЭ-300 своей работы — связанное, не отдельное замечание
            self.assertEqual(len(g["связанные_ID"]), 1, g)

    def test_unresolved_project_is_question(self):
        r = self._two_projects("99-26-ЭОМ")  # шифр в актах Б не совпадает ни с одной РД — проект работы неизвестен
        g = [g for g in r["пункты_заключения"] if "АОСР № 3" in g["где"] and ("ЛСЭ" in g["суть"])]
        self.assertTrue(g)
        self.assertTrue(all(x["статус"] == "Требует уточнения" for x in g), g)

    def test_key_ocr_downgrades_but_letter_ocr_does_not(self):
        from pto_reader.report import build_groups
        rd, a = "РД 01 [p.pdf с.1]", "АОСР № 1 [f.pdf с.1]"
        letter = S("контекст", "Письмо [l.pdf с.1]", "решение1.решение", "не согласована", file="l.pdf", check=True)
        ok = build_groups([I("X-1", "XD_MARK_RD", "РАСХОЖДЕНИЕ", [S("id_mark", a, "п3.материал1.марка", "ЛСЭ-300"),
                                                                 S("rd_mark", rd, "лента1.марка", "ЛСЭ-400", file="p.pdf")],
                            ctx=[letter])])
        self.assertEqual((ok[0]["статус"], ok[0]["кому"]), ("Подтверждено", "Подрядчику после сверки"))
        bad = build_groups([I("X-1", "XD_MARK_RD", "РАСХОЖДЕНИЕ", [S("id_mark", a, "п3.материал1.марка", "ЛСЭ-300", check=True),
                                                                  S("rd_mark", rd, "лента1.марка", "ЛСЭ-400", file="p.pdf")])])
        self.assertEqual(bad[0]["статус"], "Требует уточнения")
        self.assertIn("не считается подтверждённым", bad[0]["суть"])

    def test_word_items_not_split(self):
        from pto_reader.pipeline import run
        r = run(CTRL / "object", self.tmp / "рез")
        _, d = _docx_text(r["отчёты"]["word"])
        ps = d.paragraphs
        for k, p in enumerate(ps):
            if p.style.name.startswith("Heading 2"):
                block = []
                for q in ps[k + 1:]:
                    block.append(q)
                    if q.text.startswith("Сигналы системы"):
                        break
                self.assertTrue(p.paragraph_format.keep_with_next or p.style.paragraph_format.keep_with_next, p.text)
                for q in block[:-1]:
                    self.assertTrue(q.paragraph_format.keep_with_next, (p.text, q.text))
                for q in block:
                    self.assertTrue(q.paragraph_format.keep_together, q.text)
        from pto_reader.gui import gui_summary
        t = gui_summary(r)
        for g in r["пункты_заключения"]:
            self.assertIn(f"{g['№']}. {g['тема']}", t)
        self.assertNotIn("P1-0", t)
        self.assertNotIn("XD_", t)


class R4_WindowsLauncher(unittest.TestCase):
    """Ярлык Windows: cmd.exe читает .bat в кодовой странице OEM — кириллица в .bat разрывает команды
    (выявлено реальным запуском). Ярлык — только ASCII; русское сообщение — в .ps1 с BOM."""

    def test_bat_ascii_and_targets_exist(self):
        bats = sorted(H.ROOT.glob("*.bat"))
        self.assertEqual(len(bats), 2, bats)
        for bat in bats:
            self.assertTrue(bat.read_bytes().isascii(), f"в {bat.name} есть не-ASCII символы")
        run = next(b for b in bats if "gui.py" in b.read_text(encoding="ascii"))
        self.assertIn(r"pto_reader\gui.py", run.read_text(encoding="ascii"))
        self.assertTrue((H.ROOT / "pto_reader" / "gui.py").is_file())
        for ps in ("env_missing.ps1", "install_windows.ps1"):
            self.assertTrue((H.ROOT / "tools" / ps).read_bytes().startswith(bytes([0xEF, 0xBB, 0xBF])),
                            f"{ps}: PowerShell 5.1 читает UTF-8 только с BOM")

    def test_installer_backup_before_overwrite(self):
        t = (H.ROOT / "tools" / "install_windows.ps1").read_text(encoding="utf-8-sig")
        b, c = t.index("Copy-Item -LiteralPath $T -Destination $backup"), t.index("foreach ($f in $files)")
        self.assertLess(b, c, "резервная копия должна делаться до копирования файлов пакета")
        self.assertIn("Обновление НЕ выполнено", t)
        for guard in ("1.3.5", "PILOT", "Skills"):
            self.assertIn(guard, t)


@unittest.skipUnless(LIBS, "нет библиотек окружения читателя")
class R5_ConflictingLetters(unittest.TestCase):
    """RPT05, сквозной прогон: одна графа РД (ЛСЭ-400), две работы (АОСР № 1 и № 2) с заменой на ЛСЭ-300, два письма
    с противоположными решениями. Ни одно решение не теряется; общая формулировка «согласована» не выдаётся;
    подтверждённого замечания подрядчику нет, пока не установлено, к какой работе относится каждое письмо."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p1rep5_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, decisions):
        from test_p1_mvp2 import CLEAN, build
        import docx
        c = json.loads(json.dumps(CLEAN))
        c["project"] = [c["project"][0], "ВВГ 3х25", "40", "ЛСЭ-400"]
        c["certs"][1] = ["L-2", "01.01.2025", "31.12.2027", "Ленты сигнальные", ["ЛСЭ-300"]]
        tape = ["Лента сигнальная ЛСЭ-300", "сертификат соответствия", "L-2", "01.01.2025", "31.12.2027"]
        c["aosr"][0][5][1] = list(tape)
        c["aosr"][1][5] = [list(tape)]
        obj = self.tmp / "объект"
        build(obj, c)
        for n, dec in enumerate(decisions, 1):
            d = docx.Document()
            for t in ("АО «Заказчик»", f"Исх. № {n}/26 от 0{n}.04.2026", "О согласовании замены материалов",
                      f"Замена ленты сигнальной ЛСЭ-400 на ЛСЭ-300 — {dec}."):
                d.add_paragraph(t)
            d.save(obj / f"Письмо_{n}.docx")
        from pto_reader.pipeline import run
        return run(obj, self.tmp / "результат")

    def test_opposite_letters_keep_both_and_not_confirmed(self):
        r = self._run(["согласована", "не согласована"])
        marks = [g for g in r["пункты_заключения"] if g["тема"].startswith("Марка")]
        self.assertTrue(marks)
        text = " ".join(g["суть"] + " " + g["что_сделать"] for g in marks)
        self.assertIn("«согласована»", text)
        self.assertIn("«не согласована»", text)
        for g in marks:
            if "«не согласована»" not in g["суть"]:   # пункт, где упомянуто только согласие, недопустим
                self.fail(g["суть"])
            self.assertNotEqual(g["статус"], "Подтверждено", g["суть"])
        ids = [x for g in r["пункты_заключения"] for x in g["ID"] + g["связанные_ID"]]
        self.assertEqual(sorted(ids), sorted(i["ID"] for i in r["замечания"]))
        word, _ = _docx_text(r["отчёты"]["word"])
        self.assertIn("«не согласована»", word)
        self.assertIn("противоречат", word)

    def test_same_letters_two_works_one_item(self):
        r = self._run(["не согласована", "не согласовано"])
        marks = [g for g in r["пункты_заключения"] if g["тема"].startswith("Марка")]
        self.assertEqual(len(marks), 1, [g["суть"] for g in marks])
        self.assertEqual(len(marks[0]["ID"]), 2)
        self.assertEqual(marks[0]["статус"], "Подтверждено")
        self.assertNotIn("противоречат", marks[0]["суть"])
