"""Адресные исправления приёмки P0.2.2 (тесты проверяющего — tests/test_independent_p022.py, без изменений).

Н01: B2 — только полный текст пункта (от номера пункта до следующего пункта того же или высшего уровня, с
подпунктами и оговорками); фрагмент подтверждает точность цитаты, но не полноту требования.
Н02: B3 — только при сверенных реквизитах документа, цитате из источника именно этого документа и редакции и
установленной обязательности конкретного положения (сам документ, отсылка обязательной нормы, договор, проект).
Все тексты синтетические."""
import copy, unittest
import helpers as H  # noqa: F401
from pto_core import norms as N, basis as B
from pto_core.util import PtoError
from test_p02_2_norms import NormBase, synth_registry

P2 = ("СИНТ СП\f"
      "5. Требование пять общее.\n5.1. Подпункт пять один с условием А.\n5.2. Подпункт пять два, кроме случая Б.\n"
      "6. Требование шесть.\f"
      "8. Требование восемь.\nИзменения: пункт 7 изложить в следующей редакции: «7. Новый текст пункта семь.»")


def reg2(**doc):
    d = {"key": "СИНТ-СП", "kind": "СП", "number": "СП 0", "title": "синт СП", "requisites_status": "сверены_с_источником",
         "requisites_source": "СИНТ-СП-ИСТ", "force": "добровольный", "valid_from": "01.01.2024"}
    d.update(doc)
    return {"format": "pto-norm-registry/1", "documents": [d], "clauses": [
        {"doc": "СИНТ-СП", "no": "5", "versions": [
            {"label": "р1", "text": "5. Требование пять общее. 5.1. Подпункт пять один с условием А. "
                                    "5.2. Подпункт пять два, кроме случая Б.", "source": "СИНТ-СП-ИСТ", "page": 2}]},
        {"doc": "СИНТ-СП", "no": "5.1", "versions": [
            {"label": "р1", "text": "5.1. Подпункт пять один с условием А.", "source": "СИНТ-СП-ИСТ", "page": 2}]},
        {"doc": "СИНТ-СП", "no": "6", "versions": [
            {"label": "р1", "text": "6. Требование шесть.", "source": "СИНТ-СП-ИСТ", "page": 2}]},
        {"doc": "СИНТ-СП", "no": "7", "versions": [
            {"label": "р1", "text": "7. Новый текст пункта семь.", "source": "СИНТ-СП-ИСТ", "page": 3}]}]}


class Base2(NormBase):
    def setUp(self):
        super().setUp()
        self.src2 = self.c.tmp / "источники" / "синт_сп.txt"
        self.src2.write_text(P2, encoding="utf-8")

    def ready2(self, reg=None, kind="официальный", doc_key="СИНТ-СП", edition=None):
        with self.s.tx("s", "инженер"):
            N.add_source(self.s, {"key": "СИНТ-СП-ИСТ", "file": str(self.src2), "kind": kind, "title": "синт СП",
                                  "doc": doc_key, "edition": edition}, "инженер", self.c.case)
        self.load(reg or reg2())

    def lv(self, no, scope="прокладка КЛ", dates=("10.10.2026",)):
        return N.clause_level(self.s, N.clause_id(self.s, "СИНТ-СП", "", no), list(dates), scope)


class H01_FullClause(Base2):
    def test_full_clause_with_subclauses_B2(self):
        self.ready2()
        self.assertEqual((self.lv("5")["B"], self.lv("5")["version"]["status"]), (2, "подтверждена"))
        self.assertEqual(self.lv("5.1")["B"], 2, "подпункт целиком")
        self.assertEqual(self.lv("6")["B"], 2)
        self.assertEqual(self.lv("7")["B"], 2, "новая редакция в кавычках изменяющего текста")

    def test_fragment_or_stopped_before_subclause_is_not_full(self):
        for no, text in (("5", "5. Требование пять общее."),                       # без подпунктов 5.1, 5.2
                         ("5", "Требование пять общее. 5.1. Подпункт пять один"),     # без номера пункта
                         ("5.1", "5.1. Подпункт пять один"),                          # обрезан
                         ("6", "Требование шесть.")):
            r = reg2()
            next(c for c in r["clauses"] if c["no"] == no)["versions"][0]["text"] = text
            c = Base2("run")
            c.setUp()
            try:
                c.ready2(r)
                lv = c.lv(no)
                self.assertEqual((lv["B"], lv["version"]["status"]), (1, "фрагмент"), f"{no}: {text}")
            finally:
                c.tearDown()

    def test_declared_excerpt_stays_fragment(self):
        r = reg2()
        r["clauses"][2]["versions"][0]["extent"] = "фрагмент"
        self.ready2(r)
        self.assertEqual(self.lv("6")["version"]["status"], "фрагмент")

    def test_basis_quote_and_conditions_inside_full_text(self):
        self.ready2()
        with self.assertRaisesRegex(PtoError, "нет в тексте пункта"):
            with self.s.tx("b", "инженер"):
                B.add_basis(self.s, {"key": "b1", "kind": "СП", "norm": "СИНТ-СП", "clause": "5", "dates": ["10.10.2026"],
                                     "scope": "прокладка КЛ", "quote": "условием В", "conditions": ["кроме случая Б"]})
        with self.s.tx("b", "инженер"):
            B.add_basis(self.s, {"key": "b2", "kind": "СП", "norm": "СИНТ-СП", "clause": "5", "dates": ["10.10.2026"],
                                 "scope": "прокладка КЛ", "quote": "условием А", "conditions": ["кроме случая Б"]})


class H02_IdentityAndObligation(Base2):
    def test_source_of_other_document_rejected(self):
        with self.assertRaisesRegex(PtoError, "другого документа"):
            self.ready2(doc_key="ДРУГОЙ")

    def test_source_edition_must_match_version(self):
        r = reg2()
        r["clauses"][3]["versions"][0].update({"valid_from": "01.03.2026"})
        r["clauses"][0]["versions"][0].update({"valid_to": "31.12.2030"})
        with self.assertRaisesRegex(PtoError, "редакци"):
            self.ready2(r, edition="на:01.02.2025")

    def test_unverified_requisites_cap_B2_and_secondary_no_B2(self):
        self.ready2(reg2(requisites_status="не_сверены", requisites_source="реестр 1.3.5", force="обязательный"))
        with self.s.tx("a", "инженер"):
            N.confirm_applicability(self.s, {"doc": "СИНТ-СП", "no": "6", "dates": ["10.10.2026"], "scope": ["прокладка КЛ"],
                                             "condition": "к", "reason": "р"}, "инженер")
        r = self.lv("6")
        self.assertEqual(r["B"], 2)
        self.assertTrue(any("реквизит" in n for n in r["notes"]))

    def test_voluntary_document_needs_obligation_basis(self):
        self.ready2()
        with self.assertRaisesRegex(PtoError, "обязательность"):
            with self.s.tx("a", "инженер"):
                N.confirm_applicability(self.s, {"doc": "СИНТ-СП", "no": "6", "dates": ["10.10.2026"],
                                                 "scope": ["прокладка КЛ"], "condition": "к", "reason": "р"}, "инженер")
        with self.assertRaisesRegex(PtoError, "basis_ref"):
            with self.s.tx("a", "инженер"):
                N.confirm_applicability(self.s, {"doc": "СИНТ-СП", "no": "6", "dates": ["10.10.2026"],
                                                 "scope": ["прокладка КЛ"], "condition": "к", "reason": "р",
                                                 "basis_type": "договор"}, "инженер")
        with self.s.tx("a", "инженер"):
            N.confirm_applicability(self.s, {"doc": "СИНТ-СП", "no": "6", "dates": ["10.10.2026"], "scope": ["прокладка КЛ"],
                                             "condition": "к", "reason": "р", "basis_type": "договор",
                                             "basis_ref": "договор № 1, п. 5.1 (синт.)"}, "инженер")
        self.assertEqual(self.lv("6")["B"], 3)
        self.assertIn("договор", " ".join(self.lv("6")["notes"]))

    def test_obligation_by_reference_requires_verified_mandatory_clause(self):
        self.ready()      # СИНТ-344/пр (обязательный, сверен) из основного набора
        with self.s.tx("s", "инженер"):
            N.add_source(self.s, {"key": "СИНТ-СП-ИСТ", "file": str(self.src2), "kind": "официальный", "title": "с",
                                  "doc": "СИНТ-СП"}, "инженер", self.c.case)
        self.load(reg2())
        d = {"doc": "СИНТ-СП", "no": "6", "dates": ["10.10.2026"], "scope": ["прокладка КЛ"], "condition": "к",
             "reason": "р", "basis_type": "норма_отсылка"}
        with self.assertRaisesRegex(PtoError, "не ниже B2"):
            with self.s.tx("a", "инженер"):
                N.confirm_applicability(self.s, {**d, "basis_ref": "СИНТ-344/пр|порядок|7"}, "инженер")
        with self.s.tx("a", "инженер"):
            N.confirm_applicability(self.s, {**d, "basis_ref": "СИНТ-344/пр|порядок|6"}, "инженер")
        self.assertEqual(self.lv("6")["B"], 3)

    def test_wrong_edition_date_no_B2(self):
        self.ready()
        r = self.level("5", ["05.03.2026"])
        self.assertEqual(r["version"]["label"], "ред. 369/пр")
        self.assertNotEqual(r["version"]["text"], "5. Синтетический текст пункта пять в первой редакции.")


class H03_Migration5to6(unittest.TestCase):
    """Схема 6: столбцы источника (документ, редакция, URL, дата получения) и основания обязательности; база
    схемы 5, созданная кодом тега p0.2.2, мигрирует без изменения прежних событий и записей."""
    def test_v5_to_v6(self):
        import hashlib, json, shutil, sqlite3, tempfile
        from pathlib import Path
        from pto_core import migrate as MG, SCHEMA_VERSION
        from pto_core.store import Store
        fx = H.ROOT / "tests" / "data" / "v5_проверка"
        info = json.loads((fx / "fixture.json").read_text(encoding="utf-8"))
        self.assertEqual(info["тег"], "p0.2.2")
        for n, h in info["файлы"].items():
            self.assertEqual(hashlib.sha256((fx / n).read_bytes()).hexdigest(), h, n)
        tmp = Path(tempfile.mkdtemp(prefix="pto14_mig6_"))
        try:
            for n in ("pto.db", "anchors.log"):
                shutil.copyfile(fx / n, tmp / n)
            old = sqlite3.connect(str(fx / "pto.db"))
            ev = old.execute("SELECT seq, hash FROM event ORDER BY seq").fetchall()
            issues = old.execute("SELECT id, klass, status FROM issue ORDER BY id").fetchall()
            old.close()
            with self.assertRaisesRegex(PtoError, "migrate-schema"):
                Store.open(tmp)
            rep = MG.migrate(tmp, "инженер")
            self.assertEqual(rep["схема"], f"5 → {SCHEMA_VERSION}")
            s = Store.open(tmp)
            try:
                self.assertTrue(s.verify_log()["целостность_подтверждена"])
                self.assertEqual([tuple(r) for r in s.con.execute("SELECT seq, hash FROM event ORDER BY seq")][:len(ev)],
                                 [tuple(r) for r in ev])
                self.assertEqual([tuple(r) for r in s.con.execute("SELECT id, klass, status FROM issue ORDER BY id")],
                                 [tuple(r) for r in issues])
                cols = {r[1] for r in s.con.execute("PRAGMA table_info(norm_source)")}
                self.assertTrue({"doc_key", "edition", "url", "retrieved"} <= cols)
            finally:
                s.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
