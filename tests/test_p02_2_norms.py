"""Тесты P0.2.2: нормативная база — реестр документов и редакций, источник и дословная цитата пункта, интервалы
действия, применимость, вычисляемые уровни B0–B3, нормативные неопределённости, миграция схемы 4 → 5.

Все тексты пунктов здесь СИНТЕТИЧЕСКИЕ (документ «СИНТ-344/пр»), источник — файл, созданный тестом. Реальные
тексты нормативов в тестах не используются и не выдумываются; поставляемый реестр проверяется на отсутствие
текстов пунктов (п. 7)."""
import copy, hashlib, json, shutil, sqlite3, tempfile, unittest
from pathlib import Path
import helpers as H
from helpers import CC
from pto_core import norms as N, basis as B, findings as FI, migrate as MG, roles as RL, export as E
from pto_core import SCHEMA_VERSION
from pto_core.store import Store
from pto_core.util import PtoError

REGISTRY = H.ROOT / "profiles" / "basis" / "registry_p0.2.2.json"
FIXTURE4 = H.ROOT / "tests" / "data" / "v4_проверка"

P1 = ("СИНТ ПОРЯДОК\nстраница 1\n1. Синтетическая рекомендация.\f"
      "5. Синтетический текст пункта пять\nв первой редакции.\n"
      "6. Синтетический текст пункта шесть.\f"
      "5. Синтетический текст пункта пять во второй редакции.")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def synth_registry(**over):
    r = {"format": "pto-norm-registry/1",
         "documents": [
             {"key": "СИНТ-344/пр", "kind": "приказ", "issuer": "синтетический", "number": "344/пр", "date": "16.05.2023",
              "title": "синтетический порядок", "valid_from": "01.09.2023", "valid_to": "31.08.2029",
              "requisites_status": "сверены_с_источником", "requisites_source": "СИНТ-ИСТ", "force": "обязательный"},
             {"key": "СИНТ-369/пр", "kind": "приказ", "issuer": "синтетический", "number": "369/пр", "date": "23.06.2025",
              "title": "синтетические изменения", "requisites_status": "сверены_с_источником",
              "requisites_source": "СИНТ-ИСТ", "force": "обязательный",
              "amends": [{"doc": "СИНТ-344/пр", "part": "порядок", "clauses": ["5"], "effective_from": "01.03.2026"}]},
             {"key": "СИНТ-РЕК", "kind": "письмо", "issuer": "синтетический", "number": "1-ОГ", "title": "рекомендации",
              "requisites_status": "сверены_с_источником", "requisites_source": "СИНТ-ИСТ", "force": "рекомендательный"}],
         "clauses": [
             {"doc": "СИНТ-344/пр", "part": "порядок", "no": "5", "versions": [
                 {"label": "ред. 1", "valid_from": "01.09.2023", "valid_to": "28.02.2026",
                  "text": "5. Синтетический текст пункта пять в первой редакции.", "source": "СИНТ-ИСТ", "page": 2},
                 {"label": "ред. 369/пр", "amended_by": "СИНТ-369/пр", "valid_from": "01.03.2026", "valid_to": "31.08.2029",
                  "text": "5. Синтетический текст пункта пять во второй редакции.", "source": "СИНТ-ИСТ", "page": 3}]},
             {"doc": "СИНТ-344/пр", "part": "порядок", "no": "6", "versions": [
                 {"label": "ред. 1", "valid_from": "01.09.2023", "valid_to": "31.08.2029",
                  "text": "6. Синтетический текст пункта шесть.", "source": "СИНТ-ИСТ", "page": 2}]},
             {"doc": "СИНТ-344/пр", "part": "порядок", "no": "7", "versions": [
                 {"label": "ред. 1", "valid_from": "01.09.2023", "valid_to": "31.08.2029"}]},
             {"doc": "СИНТ-РЕК", "part": "", "no": "1", "versions": [
                 {"label": "ред. 1", "text": "1. Синтетическая рекомендация.", "source": "СИНТ-ИСТ", "page": 1}]}],
         "uncertainties": [{"ref": "СИНТ-344/пр", "kind": "иное", "note": "синтетическая неопределённость"}]}
    r.update(over)
    return r


class NormBase(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.s = self.c.s
        self.src = self.c.tmp / "источники" / "синт_порядок.txt"
        self.src.parent.mkdir()
        self.src.write_text(P1, encoding="utf-8")
        self.src_sha = sha(self.src)

    def tearDown(self):
        self.c.close()

    def add_source(self, kind="проверенный", key="СИНТ-ИСТ", actor="инженер", path=None):
        with self.s.tx("norm.source", actor):
            return N.add_source(self.s, {"key": key, "file": str(path or self.src), "kind": kind,
                                         "title": "синтетический источник", "note": "сверено тестом"},
                                actor, self.c.case)

    def load(self, reg=None, actor="инженер"):
        with self.s.tx("norm.registry", actor):
            return N.load_registry(self.s, reg or synth_registry(), actor)

    def ready(self, kind="проверенный"):
        self.add_source(kind)
        reg = synth_registry()
        if kind not in N.VERIFYING:  # вторичный источник не сверяет и реквизиты
            for d in reg["documents"]:
                d["requisites_status"] = "по_вторичному_источнику"
        self.load(reg)

    def level(self, no, dates, scope="прокладка КЛ", doc="СИНТ-344/пр", part="порядок"):
        return N.clause_level(self.s, N.clause_id(self.s, doc, part, no), dates, scope)

    def confirm(self, no, dates, scope=("прокладка КЛ",), actor="инженер", doc="СИНТ-344/пр", part="порядок"):
        with self.s.tx("norm.appl", actor):
            return N.confirm_applicability(self.s, {"doc": doc, "part": part, "no": no, "dates": list(dates),
                                                    "scope": list(scope), "condition": "кабельные линии до 1 кВ",
                                                    "reason": "сверено инженером по проекту"}, actor)


# ---------- 1. редакции по датам; изменение 369/пр — только п. 5 ----------

class N1_Editions(NormBase):
    def test_clause5_edition_by_date(self):
        self.ready()
        r = self.level("5", ["15.02.2026"])
        self.assertEqual((r["B"], r["version"]["label"]), (2, "ред. 1"))
        r = self.level("5", ["05.03.2026", "2026-03-20"])
        self.assertEqual((r["B"], r["version"]["label"]), (2, "ред. 369/пр"))
        r = self.level("5", ["20.02.2026", "05.03.2026"])
        self.assertEqual((r["B"], r["status"]), (1, "ВОПРОС_РЕДАКЦИЯ_НЕОДНОЗНАЧНА"))
        self.assertTrue(r["uncertainties"])

    def test_amendment_not_extended_to_other_clauses(self):
        self.ready()
        r = self.level("6", ["05.03.2026"])
        self.assertEqual((r["B"], r["version"]["label"], r["version"]["amended_by"]), (2, "ред. 1", None))
        r = self.level("6", ["15.02.2026", "05.03.2026"])
        self.assertEqual(r["status"], "ОДНОЗНАЧНО", "п. 6 одной редакции до и после 01.03.2026")

    def test_document_not_in_force_and_no_date(self):
        self.ready()
        self.assertEqual(self.level("6", ["01.08.2023"])["status"], "ДОКУМЕНТ_НЕ_ДЕЙСТВУЕТ")
        self.assertEqual(self.level("6", ["01.09.2029"])["status"], "ДОКУМЕНТ_НЕ_ДЕЙСТВУЕТ")
        self.assertEqual(self.level("6", [])["status"], "НЕТ_ДАТЫ")
        self.assertEqual(self.level("6", ["32.01.2026"])["status"], "ВОПРОС_РЕДАКЦИЯ_НЕ_УСТАНОВЛЕНА")
        self.assertEqual(self.level("6", ["01.08.2023"])["B"], 1)

    def test_registry_amendment_rules(self):
        self.add_source()
        bad = synth_registry()
        bad["clauses"][1]["versions"][0]["amended_by"] = "СИНТ-369/пр"   # 369 «меняет» п. 6 — не указан в amends
        with self.assertRaisesRegex(PtoError, "не указан в перечне изменяемых"):
            self.load(bad)
        bad = synth_registry()
        bad["clauses"][0]["versions"] = bad["clauses"][0]["versions"][:1]  # п. 5 изменён, а редакции 369 нет
        bad["clauses"][0]["versions"][0]["valid_to"] = "31.08.2029"
        with self.assertRaisesRegex(PtoError, "нет редакции"):
            self.load(bad)
        bad = synth_registry()
        bad["clauses"][0]["versions"][1]["valid_from"] = "01.02.2026"  # не совпадает с датой изменения
        with self.assertRaisesRegex(PtoError, "дат"):
            self.load(bad)
        bad = synth_registry()
        bad["clauses"][0]["versions"][0]["valid_to"] = "10.03.2026"  # пересечение редакций
        with self.assertRaisesRegex(PtoError, "пересека"):
            self.load(bad)
        self.assertEqual(self.s.one("SELECT COUNT(*) n FROM norm_doc")["n"], 0, "ошибка — ничего не загружено")


# ---------- 2. цитата и источник ----------

class N2_Quotes(NormBase):
    def test_quote_must_be_verbatim_in_source_page(self):
        self.add_source()
        reg = synth_registry()
        reg["clauses"][0]["versions"][0]["text"] = "5. Синтетический текст пункта пять в ПЕРВОЙ редакции."
        with self.assertRaisesRegex(PtoError, "отсутствует дословно"):
            self.load(reg)
        reg = synth_registry()
        reg["clauses"][1]["versions"][0]["page"] = 3  # текст есть, но на другой странице
        with self.assertRaisesRegex(PtoError, "отсутствует дословно"):
            self.load(reg)
        reg = synth_registry()
        reg["clauses"][1]["versions"][0]["source"] = "НЕТ-ТАКОГО"
        with self.assertRaisesRegex(PtoError, "источник"):
            self.load(reg)
        self.load()  # переносы строк и пробелы источника не мешают (п. 5 ред. 1 разбит переносом)
        v = self.level("5", ["15.02.2026"])["version"]
        self.assertEqual((v["status"], v["page"]), ("подтверждена", 2))

    def test_secondary_source_keeps_basis_unverified(self):
        self.ready(kind="вторичный")
        r = self.level("5", ["15.02.2026"])
        self.assertEqual((r["B"], r["version"]["status"]), (1, "вторичный_источник"))

    def test_text_without_source_unverified_and_missing_text(self):
        self.add_source()
        reg = synth_registry()
        reg["clauses"][1]["versions"][0].pop("source")
        reg["clauses"][1]["versions"][0].pop("page")
        self.load(reg)
        self.assertEqual(self.level("6", ["15.02.2026"])["B"], 1)
        r = self.level("7", ["15.02.2026"])
        self.assertEqual((r["B"], r["version"]["status"]), (1, "текст_отсутствует"))
        self.assertTrue(any("текст" in u for u in r["uncertainties"]))

    def test_late_text_filled_once_and_verified(self):
        self.ready()
        with self.assertRaisesRegex(PtoError, "отсутствует дословно"):
            with self.s.tx("t", "инженер"):
                N.set_text(self.s, {"doc": "СИНТ-344/пр", "part": "порядок", "no": "7", "label": "ред. 1",
                                    "text": "7. Выдуманный текст.", "source": "СИНТ-ИСТ", "page": 2}, "инженер")
        with self.assertRaisesRegex(PtoError, "уже"):
            with self.s.tx("t", "инженер"):
                N.set_text(self.s, {"doc": "СИНТ-344/пр", "part": "порядок", "no": "6", "label": "ред. 1",
                                    "text": "6. Синтетический текст пункта шесть.", "source": "СИНТ-ИСТ", "page": 2},
                           "инженер")

    def test_source_file_only_read_and_copied(self):
        self.add_source()
        self.assertEqual(sha(self.src), self.src_sha)
        row = self.s.one("SELECT * FROM norm_source WHERE key='СИНТ-ИСТ'")
        self.assertEqual(row["sha256"], self.src_sha)
        self.assertEqual(sha(self.c.case / row["copy_path"]), self.src_sha)
        self.assertEqual(row["pages"], 3)
        with self.assertRaisesRegex(PtoError, "вид источника"):
            self.add_source(kind="интернет", key="X")
        rep = N.verify_sources(self.s)
        self.assertTrue(rep["источники_не_изменены"])
        (self.c.case / row["copy_path"]).write_text("подмена", encoding="utf-8")
        self.assertFalse(N.verify_sources(self.s)["источники_не_изменены"])


# ---------- 3. B3 только при подтверждённой применимости ----------

class N3_Applicability(NormBase):
    def test_B3_requires_engineer_confirmation_and_scope(self):
        self.ready()
        self.assertEqual(self.level("5", ["05.03.2026"])["B"], 2)
        with self.assertRaisesRegex(PtoError, "инженер"):
            self.confirm("5", ["05.03.2026"], actor="критик")
        self.confirm("5", ["05.03.2026"])
        self.assertEqual(self.level("5", ["05.03.2026"])["B"], 3)
        self.assertEqual(self.level("5", ["05.03.2026"], scope="монтаж лотка")["B"], 2, "другая область")
        self.assertEqual(self.level("5", ["05.03.2026"], scope="")["B"], 2, "область основания не указана")
        self.assertEqual(self.level("5", ["15.02.2026"])["B"], 2, "применимость редакции 369 не переносится на ред. 1")

    def test_no_applicability_without_verified_text(self):
        self.ready(kind="вторичный")
        with self.assertRaisesRegex(PtoError, "B2"):
            self.confirm("5", ["05.03.2026"])

    def test_no_applicability_for_recommendation_or_unclear_edition(self):
        self.ready()
        with self.assertRaisesRegex(PtoError, "рекомендательн"):
            self.confirm("1", ["05.03.2026"], doc="СИНТ-РЕК", part="")
        with self.assertRaisesRegex(PtoError, "редакц"):
            self.confirm("5", ["20.02.2026", "05.03.2026"])
        self.assertEqual(self.level("1", ["05.03.2026"], doc="СИНТ-РЕК", part="")["B"], 2)

    def test_revoked_engineer_confirmation_not_counted(self):
        self.ready()
        self.confirm("5", ["05.03.2026"], actor="инженер ПТО")
        self.assertEqual(self.level("5", ["05.03.2026"])["B"], 3)
        with self.s.tx("r", "инженер"):
            RL.revoke(self.s, "инженер", "инженер ПТО", "проверка")
        self.assertEqual(self.level("5", ["05.03.2026"])["B"], 2)


# ---------- 4. основания дела: B вычисляется, а не заявляется ----------

class N4_Basis(NormBase):
    def add_basis(self, b, actor="инженер"):
        with self.s.tx("t", actor):
            B.add_basis(self.s, b)
        row = self.s.one("SELECT * FROM basis WHERE key=?", (b["key"],))
        return B.basis_level(self.s, row["id"])

    def test_declared_level_ignored_for_normative(self):
        self.ready()
        self.assertEqual(self.add_basis({"key": "по-названию", "kind": "норматив", "ref": "приказ 344/пр", "B": 3,
                                         "quote": "любой текст", "confirmed_by": "инженер"}), 1)
        self.assertEqual(self.add_basis({"key": "п5", "kind": "норматив", "norm": "СИНТ-344/пр", "part": "порядок",
                                         "clause": "5", "dates": ["05.03.2026"], "scope": "прокладка КЛ", "B": 3}), 2)
        self.confirm("5", ["05.03.2026"])
        self.assertEqual(B.basis_level(self.s, self.s.one("SELECT id FROM basis WHERE key='п5'")["id"]), 3)
        with self.assertRaisesRegex(PtoError, "не найден"):
            self.add_basis({"key": "нет", "kind": "норматив", "norm": "СИНТ-344/пр", "part": "порядок", "clause": "99",
                            "dates": ["05.03.2026"]})

    def test_non_normative_B3_needs_engineer(self):
        self.assertEqual(self.add_basis({"key": "дог", "kind": "договор", "B": 3, "quote": "п. 5.1",
                                         "confirmed_by": "критик"}), 2)
        self.assertEqual(self.add_basis({"key": "дог2", "kind": "договор", "B": 3, "quote": "п. 5.1",
                                         "confirmed_by": "инженер ПТО"}), 3)

    def test_violation_only_with_B3_and_ids_kept(self):
        c = H.Case()
        try:
            c.full(second_reading=True)
            s = c.s
            ids_before = {r["anchor_key"]: r["id"] for r in s.q("SELECT id, anchor_key FROM issue")}
            src = c.tmp / "ист.txt"
            src.write_text(P1, encoding="utf-8")
            with s.tx("n", "инженер"):
                N.add_source(s, {"key": "СИНТ-ИСТ", "file": str(src), "kind": "проверенный", "title": "синт"},
                             "инженер", c.case)
                N.load_registry(s, synth_registry(), "инженер")
                B.add_basis(s, {"key": "СИНТ-п6", "kind": "норматив", "norm": "СИНТ-344/пр", "part": "порядок",
                                "clause": "6", "dates": ["06.10.2026"], "scope": "прокладка КЛ"})
                B.set_approval_scope(s, {"subject": "кабель_КЛ1", "complete": True, "confirmed_by": "инженер ПТО",
                                         "confirmed_date": "01.11.2026"})
            FI.submit_agent_proposals(s, [{"rule": "AGENT_NORM_T", "kind": "violation", "docs": ["АОСР-6", "СЕРТ-КАБЕЛЬ"],
                                           "field": "п6", "subject": "кабель_КЛ1", "attribute": "нд",
                                           "facts": ["a6-nd", "cab-nd"], "basis": "СИНТ-п6", "title": "нд"}], "агент")
            iid = s.one("SELECT id FROM issue WHERE rule='AGENT_NORM_T'")["id"]
            FI.review(s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "акт и сертификат различаются")
            self.assertEqual(s.get("issue", iid)["klass"], "РАСХОЖДЕНИЕ", "B2: нарушения нет")
            with s.tx("a", "инженер"):
                N.confirm_applicability(s, {"doc": "СИНТ-344/пр", "part": "порядок", "no": "6", "dates": ["06.10.2026"],
                                            "scope": ["прокладка КЛ"], "condition": "КЛ до 1 кВ",
                                            "reason": "по проекту"}, "инженер")
            FI.submit_agent_proposals(s, [{"rule": "AGENT_NORM_T", "kind": "violation", "docs": ["АОСР-6", "СЕРТ-КАБЕЛЬ"],
                                           "field": "п6", "subject": "кабель_КЛ1", "attribute": "нд",
                                           "facts": ["a6-nd", "cab-nd"], "basis": "СИНТ-п6", "title": "нд"}], "агент")
            FI.review(s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "проверено при B3")
            self.assertEqual(s.get("issue", iid)["klass"], "НАРУШЕНИЕ")
            c.cross()
            ids_after = {r["anchor_key"]: r["id"] for r in s.q("SELECT id, anchor_key FROM issue")}
            self.assertEqual({k: ids_after[k] for k in ids_before}, ids_before)
            self.assertTrue(s.verify_log()["целостность_подтверждена"])
        finally:
            c.close()


# ---------- 5. права ----------

class N5_Roles(NormBase):
    def test_only_engineer_manages_norms(self):
        for who in ("критик", "агент", "читатель"):
            with self.assertRaisesRegex(PtoError, "инженер", msg=who):
                self.add_source(actor=who)
        self.add_source()
        for who in ("критик", "агент", "читатель"):
            with self.assertRaisesRegex(PtoError, "инженер", msg=who):
                self.load(actor=who)


# ---------- 6. неопределённости и отчёт ----------

class N6_Uncertainties(NormBase):
    def test_uncertainties_recorded_and_reported(self):
        self.add_source()
        reg = synth_registry()
        reg["documents"][0]["requisites_status"] = "не_сверены"
        self.load(reg)
        rep = N.report(self.s)
        kinds = {u["kind"] for u in rep["неопределённости"]}
        self.assertTrue({"реквизиты_не_сверены", "текст_отсутствует", "иное"} <= kinds)
        d = next(x for x in rep["документы"] if x["key"] == "СИНТ-344/пр")
        self.assertEqual(d["реквизиты"], "не_сверены")
        self.assertEqual(self.level("6", ["15.02.2026"])["B"], 2, "реквизиты не сверены — отмечено, текст пункта сверен")


# ---------- 7. поставляемый реестр: только реквизиты из локальных источников, без текстов ----------

class N7_ShippedRegistry(NormBase):
    def test_shipped_registry_has_no_invented_texts(self):
        reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
        self.assertEqual(reg["format"], "pto-norm-registry/1")
        for c in reg["clauses"]:
            for v in c["versions"]:
                self.assertFalse(v.get("text"), f"{c['doc']} {c['no']}: текст пункта без официального источника")
                self.assertFalse(v.get("source"))
        for d in reg["documents"]:
            self.assertNotEqual(d["requisites_status"], "сверены_с_источником", d["key"])
            self.assertTrue(d.get("requisites_source"), d["key"])
        keys = {d["key"] for d in reg["documents"]}
        self.assertTrue({"344/пр", "369/пр", "ГрК РФ"} <= keys)

    def test_shipped_registry_loads_all_B1_and_369_only_clause5(self):
        reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
        self.load(reg)
        for c in self.s.q("SELECT * FROM norm_clause"):
            for d in (["15.02.2026"], ["05.03.2026"], ["01.11.2026"]):
                self.assertLessEqual(N.clause_level(self.s, c["id"], d, "прокладка КЛ")["B"], 1)
        r = self.level("5", ["05.03.2026"], doc="344/пр")
        self.assertEqual((r["version"]["amended_by_key"], r["status"]), ("369/пр", "ОДНОЗНАЧНО"))
        r = self.level("5", ["15.02.2026"], doc="344/пр")
        self.assertIsNone(r["version"]["amended_by_key"])
        amends = [a for a in self.s.q("SELECT * FROM norm_amend")]
        self.assertEqual([json.loads(a["clauses_json"]) for a in amends], [["5"]])
        notes = " ".join(u["note"] for u in N.report(self.s)["неопределённости"])
        self.assertIn("приложени", notes)


# ---------- 8. миграция 4 → 5 и цепочка 3 → 5 ----------

class N8_Migration(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pto14_mig5_"))
        self.case = self.tmp / "проверка"
        self.case.mkdir()
        for n in ("pto.db", "anchors.log"):
            shutil.copyfile(FIXTURE4 / n, self.case / n)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fixture_made_by_p021(self):
        info = json.loads((FIXTURE4 / "fixture.json").read_text(encoding="utf-8"))
        self.assertEqual(info["тег"], "p0.2.1")
        for n, h in info["файлы"].items():
            self.assertEqual(sha(FIXTURE4 / n), h, n)

    def test_v4_to_v5_preserves_everything(self):
        with self.assertRaisesRegex(PtoError, "migrate-schema"):
            Store.open(self.case)
        old = sqlite3.connect(str(FIXTURE4 / "pto.db"))
        ev = old.execute("SELECT seq, ts, actor, kind, payload, prev_hash, hash FROM event ORDER BY seq").fetchall()
        tables = [r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('event')")]
        rows = {t: old.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in tables}
        old.close()
        rep = MG.migrate(self.case, "инженер")
        self.assertEqual(rep["схема"], f"4 → {SCHEMA_VERSION}")
        s = Store.open(self.case)
        try:
            self.assertTrue(s.verify_log()["целостность_подтверждена"])
            new = s.con.execute("SELECT seq, ts, actor, kind, payload, prev_hash, hash FROM event ORDER BY seq").fetchall()
            self.assertEqual([tuple(r) for r in new[:len(ev)]], [tuple(r) for r in ev])
            self.assertEqual(len(new), len(ev) + 1)
            for t, rs in rows.items():
                n = len(rs[0]) if rs else 0
                cur = [tuple(r)[:n] for r in s.con.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()]
                if t == "meta":
                    keep = lambda xs: [x for x in xs if x[0] not in MG.SERVICE_META]
                    cur, rs = keep(cur), keep([tuple(r) for r in rs])
                self.assertEqual(cur, [tuple(r) for r in rs], t)
            self.assertEqual(s.meta("schema_version"), str(SCHEMA_VERSION))
            with s.tx("n", "инженер"):
                N.load_registry(s, json.loads(REGISTRY.read_text(encoding="utf-8")), "инженер")
            self.assertTrue(s.verify_log()["целостность_подтверждена"])
        finally:
            s.close()

    def test_v4_migration_needs_existing_engineer(self):
        with self.assertRaisesRegex(PtoError, "инженер"):
            MG.migrate(self.case, "критик")


# ---------- 9. CLI ----------

class N9_Cli(unittest.TestCase):
    def test_cli_flow(self):
        tmp = Path(tempfile.mkdtemp(prefix="pto14_ncli_"))
        try:
            obj, case = tmp / "объект", tmp / "проверка"
            CC.write_files(obj)
            src = tmp / "источник.txt"
            src.write_text(P1, encoding="utf-8")
            reg = tmp / "реестр.json"
            reg.write_text(json.dumps(synth_registry(), ensure_ascii=False), encoding="utf-8")
            self.assertEqual(H.cli("init-case", "--case", case, "--object-root", obj, "--prefix", "T")[0], 0)
            code, out, err = H.cli("add-norm-source", "--case", case, "--key", "СИНТ-ИСТ", "--file", src,
                                   "--kind", "проверенный", "--title", "синт")
            self.assertEqual(code, 0, err)
            code, out, err = H.cli("load-norms", "--case", case, "--registry", reg)
            self.assertEqual(code, 0, err)
            code, out, err = H.cli("norm-level", "--case", case, "--doc", "СИНТ-344/пр", "--part", "порядок",
                                   "--no", "5", "--date", "05.03.2026", "--scope", "прокладка КЛ")
            self.assertEqual((code, json.loads(out)["B"]), (0, 2), err)
            code, out, err = H.cli("confirm-applicability", "--case", case, "--doc", "СИНТ-344/пр", "--part", "порядок",
                                   "--no", "5", "--date", "05.03.2026", "--scope", "прокладка КЛ",
                                   "--condition", "КЛ", "--reason", "по проекту")
            self.assertEqual(code, 0, err)
            code, out, err = H.cli("norms-report", "--case", case)
            self.assertEqual(code, 0, err)
            self.assertIn("неопределённости", json.loads(out))
            self.assertEqual(H.cli("verify-log", "--case", case)[0], 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
