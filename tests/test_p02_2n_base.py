"""P0.2.2n: настоящая нормативная база из сетевых источников (profiles/basis/registry_p0.2.2n.json).

Проверяется: происхождение каждого файла (SHA-256 по манифесту, официальные PDF), воспроизводимость сверки пунктов
с официальной публикацией, способность сверки отклонять искажённые тексты, выбор редакции п. 5 порядка 344/пр по
датам (369/пр — только п. 5), уровни B (B2 только для сверенных полных пунктов, вторичный ГрК — B1, B3 только после
подтверждения инженером и при основании обязательности), отсутствие невыверенных текстов."""
import hashlib, json, sys, unittest
from pathlib import Path
import helpers as H
from pto_core import norms as N, basis as B
from pto_core.util import PtoError

sys.path.insert(0, str(H.ROOT / "tools"))
import norm_build as NB  # noqa: E402
import load_norm_base as LB  # noqa: E402

BASIS = H.ROOT / "profiles" / "basis"
S = BASIS / "sources"
REG = json.loads((BASIS / "registry_p0.2.2n.json").read_text(encoding="utf-8"))
CC = json.loads((BASIS / "crosscheck_344.json").read_text(encoding="utf-8"))
MAN = json.loads((S / "sources.json").read_text(encoding="utf-8"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class R1_Provenance(unittest.TestCase):
    def test_files_match_manifest_and_official_pdf(self):
        for s in MAN["sources"]:
            self.assertEqual(sha(S / s["file"]), s["sha256"], s["key"])
            self.assertTrue(s["url"].startswith(("http://", "https://")) and s["retrieved"], s["key"])
        for f, h in (("0001202306010019.pdf", "294787d322ff7048b8699d2b7183e0e97ac4375f9c0bef3a443ebe356fe947d7"),
                     ("0001202507220009.pdf", "ac4c01cfdd3f489dd8811542d34dbde026b627af89cc0458c91adf989ce013e5")):
            self.assertEqual(sha(S / "official_pdf" / f), h)
        for f, pdf in (("344_official_ocr.json", "0001202306010019.pdf"), ("369_official_ocr.json", "0001202507220009.pdf")):
            self.assertEqual(json.loads((S / f).read_text(encoding="utf-8"))["input_sha256"], sha(S / "official_pdf" / pdf))

    def test_official_records_confirm_requisites(self):
        r344 = (S / "344_official_record.txt").read_text(encoding="utf-8")
        for x in ("от 16.05.2023 № 344/пр", "Зарегистрирован 31.05.2023 № 73652", "0001202306010019"):
            self.assertIn(x, r344)
        r369 = (S / "369_official_record.txt").read_text(encoding="utf-8")
        for x in ("от 23.06.2025 № 369/пр", "О внесении изменений в пункт 5 порядка", "Зарегистрирован 22.07.2025 № 83006"):
            self.assertIn(x, r369)
        g = (S / "gost_51872_record.txt").read_text(encoding="utf-8")
        for x in ("1479-ст", "22.10.2024", "01.11.2024", "Действует"):
            self.assertIn(x, g)


class R2_Crosscheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = NB.ocr_pages(S / "ocr" / "ocr344.json")
        cls.a = NB.ocr_pages(S / "ocr" / "ocr344b.json")
        cls.t = {(r["part"], r["no"], r["label"]): r["text"] for r in CC}

    def rng(self, part):
        return {"приказ": (1, 2), "состав": (3, 4), "порядок": (27, 29)}[part]

    def test_shipped_crosscheck_reproducible(self):
        for r in CC:
            if r["label"].startswith("ред. приказа 369"):
                continue
            text = r["text"]
            got = NB.check(text, self.p, self.a, self.rng(r["part"]))
            self.assertEqual(got["status"], r["status"], f"{r['part']} {r['no']}")

    def test_altered_texts_rejected(self):
        L = "ред. приказа 344/пр"
        t = self.t
        cases = [("порядок", "7", "не предусмотрен", "предусмотрен"), ("порядок", "7", "пяти рабочих", "десяти рабочих"),
                 ("порядок", "7", "части 16", "части 15"), ("состав", "3", "N 3", "N 4"),
                 ("порядок", "2", "Застройщик,", "Подрядчик,"), ("порядок", "2", "в соответствии с перечнем", "без учета перечня"),
                 ("порядок", "4", "усиленной неквалифицированной", "усиленной квалифицированной"),
                 ("порядок", "4", "трех месяцев", "шести месяцев"), ("порядок", "4", "вводятся в действие", "не вводятся в действие"),
                 ("состав", "11", "лабораторных и ", ""), ("порядок", "9", "резервное копирование", "копирование"),
                 ("порядок", "9", "хранится", "уничтожается"),
                 ("порядок", "3", "представителем лица, непосредственно выполнившим работы, исполнение которых отражается "
                                  "в исполнительной документации;", "")]
        for part, no, old, new in cases:
            src = t[(part, no, L)]
            self.assertIn(old, src)
            r = NB.check(src.replace(old, new, 1), self.p, self.a, self.rng(part))
            self.assertEqual(r["status"], "расхождение", f"{part} {no}: «{old}» → «{new}»")

    def test_unreadable_digit_not_verified(self):
        r = next(x for x in CC if (x["part"], x["no"]) == ("приказ", "1"))
        self.assertEqual(r["status"], "расхождение", "OCR не читает «№ 1» — пункт не подтверждается автоматически")


class R3_Levels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = H.Case()
        cls.s = cls.c.s
        cls.cnt = LB.load(cls.s, "инженер")

    @classmethod
    def tearDownClass(cls):
        cls.c.close()

    def lv(self, doc, part, no, dates, scope="прокладка КЛ"):
        return N.clause_level(self.s, N.clause_id(self.s, doc, part, no), dates, scope)

    def test_counts(self):
        rep = N.report(self.s)["сводка"]
        self.assertEqual(rep["полностью_подтверждено"], 25)
        self.assertEqual(self.cnt["текстов_подтверждено"], 25)
        self.assertTrue(N.verify_sources(self.s)["источники_не_изменены"])

    def test_clause5_editions_and_369_only_clause5(self):
        r = self.lv("344/пр", "порядок", "5", ["15.02.2026"])
        self.assertEqual((r["B"], r["version"]["label"]), (2, "ред. приказа 344/пр"))
        self.assertNotIn("LandXML", r["version"]["text"])
        r = self.lv("344/пр", "порядок", "5", ["05.03.2026"])
        self.assertEqual((r["B"], r["version"]["amended_by_key"]), (2, "369/пр"))
        self.assertIn("LandXML", r["version"]["text"])
        self.assertEqual(self.lv("344/пр", "порядок", "5", ["20.02.2026", "05.03.2026"])["B"], 1)
        r = self.lv("344/пр", "порядок", "6", ["05.03.2026"])
        self.assertEqual((r["B"], r["version"]["amended_by_key"]), (2, None))
        self.assertEqual([json.loads(a["clauses_json"]) for a in self.s.q("SELECT * FROM norm_amend")], [["5"]])

    def test_validity_period(self):
        self.assertEqual(self.lv("344/пр", "состав", "3", ["31.08.2023"])["status"], "ДОКУМЕНТ_НЕ_ДЕЙСТВУЕТ")
        self.assertEqual(self.lv("344/пр", "состав", "3", ["01.09.2023"], "иная область")["B"], 2)
        self.assertEqual(self.lv("344/пр", "состав", "3", ["01.09.2029"])["status"], "ДОКУМЕНТ_НЕ_ДЕЙСТВУЕТ")

    def test_unverified_and_secondary_stay_B1(self):
        self.assertEqual(self.lv("344/пр", "приказ", "1", ["01.10.2026"])["B"], 1)
        r = self.lv("ГрК РФ", "", "ст. 52", ["01.10.2026"])
        self.assertEqual((r["B"], r["version"]["status"]), (1, "вторичный_источник"))
        self.assertEqual(self.lv("ГрК РФ", "", "ст. 52", ["01.10.2025"])["B"], 1, "редакции до 01.09.2026 не внесены")
        self.assertEqual(self.lv("ПУЭ", "", "гл. 2.3", ["01.10.2026"])["B"], 1)

    def test_B3_only_after_engineer_and_obligation(self):
        d = {"doc": "344/пр", "part": "состав", "no": "3", "dates": ["10.10.2026"], "scope": ["прокладка КЛ"],
             "condition": "скрытые работы при прокладке КЛ", "reason": "проект ЭОМ, договор"}
        self.assertEqual(self.lv("344/пр", "состав", "3", ["10.10.2026"])["B"], 2)
        with self.assertRaisesRegex(PtoError, "инженер"):
            with self.s.tx("a", "критик"):
                N.confirm_applicability(self.s, d, "критик")
        with self.s.tx("a", "инженер"):
            N.confirm_applicability(self.s, d, "инженер")
        self.assertEqual(self.lv("344/пр", "состав", "3", ["10.10.2026"])["B"], 3)
        self.assertEqual(self.lv("344/пр", "состав", "3", ["10.10.2026"], "монтаж лотка")["B"], 2)
        with self.assertRaisesRegex(PtoError, "B2"):  # ГрК — вторичный текст
            with self.s.tx("a", "инженер"):
                N.confirm_applicability(self.s, {**d, "doc": "ГрК РФ", "part": "", "no": "ст. 52"}, "инженер")

    def test_wrong_edition_source_rejected(self):
        reg = {"format": "pto-norm-registry/1", "documents": [], "clauses": [{"doc": "344/пр", "part": "порядок", "no": "5.x",
               "versions": [{"label": "ошибка", "amended_by": "369/пр", "valid_from": "01.03.2026",
                             "text": "5.x. текст", "source": "344-ПРОВ-2023", "page": 28}]}]}
        with self.assertRaises(PtoError):
            with self.s.tx("r", "инженер"):
                N.load_registry(self.s, reg, "инженер")

    def test_incomplete_quote_is_fragment_and_other_doc_rejected(self):
        t = next(r["text"] for r in CC if (r["part"], r["no"]) == ("порядок", "8"))
        cl = self.s.get("norm_clause", N.clause_id(self.s, "344/пр", "порядок", "8"))
        v = {"amended_by": None, "valid_from": "2023-09-01", "valid_to": "2029-08-31"}
        self.assertEqual(N._verify_text(self.s, t, "344-ПРОВ-2023", 29, "т", cl, v)[1], "подтверждена")
        self.assertEqual(N._verify_text(self.s, t[:40], "344-ПРОВ-2023", 29, "т", cl, v)[1], "фрагмент")
        reg = {"format": "pto-norm-registry/1", "documents": [{"key": "344-КОПИЯ-ТЕСТ", "kind": "приказ", "number": "т",
               "requisites_status": "не_сверены", "requisites_source": "тест", "force": "обязательный"}],
               "clauses": [{"doc": "344-КОПИЯ-ТЕСТ", "part": "порядок", "no": "8", "versions": [
                   {"label": "р", "text": t, "source": "344-ПРОВ-2023", "page": 29}]}]}
        with self.assertRaisesRegex(PtoError, "другого документа"):
            with self.s.tx("r", "инженер"):
                N.load_registry(self.s, reg, "инженер")

    def test_voluntary_standard_needs_obligation_basis(self):
        doc = self.s.one("SELECT * FROM norm_doc WHERE key='ГОСТ Р 51872-2024'")
        self.assertEqual((doc["force"], doc["requisites_status"]), ("добровольный", "сверены_с_источником"))

    def test_basis_by_title_only_B1(self):
        with self.s.tx("b", "инженер"):
            B.add_basis(self.s, {"key": "по-названию-344", "kind": "приказ", "ref": "приказ 344/пр", "B": 3,
                                 "quote": "акты освидетельствования скрытых работ", "confirmed_by": "инженер"})
        self.assertEqual(B.basis_level(self.s, self.s.one("SELECT id FROM basis WHERE key='по-названию-344'")["id"]), 1)


class R4_NoInventedTexts(unittest.TestCase):
    def test_every_text_has_source_and_is_verbatim(self):
        files = {s["key"]: (S / s["file"]).read_text(encoding="utf-8") for s in MAN["sources"] if s["file"].endswith(".txt")}
        kinds = {s["key"]: s["kind"] for s in MAN["sources"]}
        verified = {(r["part"], r["no"], r["label"]) for r in CC if r["status"] == "сверено"}
        for c in REG["clauses"]:
            for v in c["versions"]:
                if not v.get("text"):
                    continue
                self.assertIn(v["source"], files, f"{c['doc']} {c['no']}")
                self.assertIn(N.norm_ws(v["text"]), N.norm_ws(files[v["source"]]), f"{c['doc']} {c['no']}")
                if kinds[v["source"]] == "проверенный":
                    lab = "ред. приказа 344/пр" if not v.get("amended_by") else "ред. приказа 369/пр (подпункты «в», «г»)"
                    self.assertIn((c["part"], c["no"], lab), verified, f"{c['no']}: текст без сверки с официальной публикацией")


if __name__ == "__main__":
    unittest.main()
