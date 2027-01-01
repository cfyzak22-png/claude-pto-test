"""Тесты P0.2.1: происхождение данных (запуски читателей, независимость F2, привязка доказательств), роли участников,
миграция схемы 3 → 4, ZIP с кириллическими именами. Все данные синтетические; реальные документы не читаются.

Главный критерий: неподтверждённый текст не становится подтверждённым фактом из-за заданных метаданных или
повторения одного и того же чтения."""
import hashlib, json, shutil, sqlite3, sys, tempfile, unittest, zipfile
from pathlib import Path
import helpers as H
from helpers import CC
from pto_core import facts as F, findings as FI, provenance as P, roles as RL, manifest as M, export as E
from pto_core import migrate as MG, basis as B
from pto_core.store import Store
from pto_core import SCHEMA_VERSION
from pto_core.util import PtoError

sys.path.insert(0, str(H.ROOT / "tools"))
import ziputil  # noqa: E402

PDF, XLSX, RD = "03_ИД/Комплект_синт.pdf", "02_Смета/Смета_синт.xlsx", "01_РД/ЭОМ_синт.pdf"
DOC, PF = "АОСР-4", 8  # АОСР-4 — страницы 8–9 сводного PDF контрольного комплекта
FIXTURE = H.ROOT / "tests" / "data" / "v3_проверка"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.s = self.c.s
        self.c.intake()
        self.c.load(CC.build())
        self.n = 0

    def tearDown(self):
        self.c.close()

    def blk(self, text="ЛСЭ-777", zone="Z", page=1, field="", pf=PF):
        return {"page": (pf + page - 1) if pf else None, "zone": zone, "field_path": field, "text": text}

    def reg(self, key, tool, method, blocks, file=PDF, declared_sha=None, out_sha=None, launched="читатель",
            actor="читатель", out_tool=None):
        real = sha(self.c.obj / file)
        out = {"format": "pto-reader-output/1", "tool": out_tool or tool, "tool_version": "1", "method": method,
               "input_sha256": out_sha or real, "blocks": blocks}
        op = self.c.tmp / "вывод" / f"{key}.json"
        op.parent.mkdir(exist_ok=True)
        op.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        d = {"key": key, "tool": tool, "tool_version": "1", "method": method, "file": file,
             "input_sha256": declared_sha or real, "output": str(op), "launched_by": launched}
        with self.s.tx("t", actor):
            return P.register_run(self.s, d, actor, self.c.case)

    def ev(self, key, run, quote="ЛСЭ-777", zone="Z", page=1, method=None, doc=DOC, **kw):
        r = P.run_by_key(self.s, run)
        e = {"key": key, "doc": doc, "page": page, "zone": zone, "quote_raw": quote,
             "method": method or r["method"], "reader_run": run, **kw}
        with self.s.tx("t", "инженер"):
            F.add_evidence(self.s, e, self.c.case)
        return key

    def fact(self, key, evs, value="ЛСЭ-777", doc=DOC, **kw):
        with self.s.tx("t", "инженер"):
            F.add_fact(self.s, {"key": key, "doc": doc, "subject": "лента_сигнальная", "attribute": "марка",
                                "value_raw": value, "evidence": evs, "link_level": 2, "link_basis": "позиция", **kw})
        return self.s.one("SELECT F FROM fact WHERE key=?", (key,))["F"]

    def layer_and_ocr(self, text="ЛСЭ-777", ocr_text=None):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(text)])
        self.reg("O", "image-ocr", "ocr", [self.blk(ocr_text or text)])


# ---------- 1. главный критерий: F2 только от независимых инструментальных чтений ----------

class P1_IndependenceF2(Base):
    def test_layer_plus_image_same_place_F2(self):
        """Сверка текстового слоя с видимым изображением (слой + OCR одного места) — F2 (положительный случай)."""
        self.layer_and_ocr()
        self.assertEqual(self.fact("f", [self.ev("e1", "L"), self.ev("e2", "O")]), 2)

    def test_confirmed_text_block_F2_and_flag_alone_F1(self):
        self.layer_and_ocr()
        with self.s.tx("t", "инженер"):
            F.add_text_block(self.s, {"key": "tb", "doc": DOC, "page": 1, "zone": "Z", "text_raw": "ЛСЭ-777",
                                      "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"], "reader_run": "L"})
        self.assertEqual(self.s.one("SELECT F FROM text_block WHERE key='tb'")["F"], 1, "отметка видимости — метаданные")
        with self.s.tx("t", "инженер"):
            F.add_evidence(self.s, {"key": "etb", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "ЛСЭ-777",
                                    "method": "текстовый_слой", "text_block": "tb"})
        self.assertEqual(self.fact("f1", ["etb"]), 1)
        with self.s.tx("t", "читатель"):
            agrees, Fb = P.confirm(self.s, {"text_block": "tb", "reader_run": "O"}, "читатель")
        self.assertEqual((agrees, Fb), (1, 2))
        self.assertEqual(self.fact("f2", ["etb"]), 2, "доказательство подтверждённого блока несёт оба запуска")

    def test_repeat_of_same_tool_not_F2(self):
        """Два запуска одного инструмента (версии и написание названия не важны) — не независимы, даже если заявлены
        разные методы."""
        self.reg("A", "Tesseract-OCR 5.3", "ocr", [self.blk()])
        self.reg("B", "tesseract_ocr v5.4", "текстовый_слой", [self.blk()])
        self.assertEqual(self.fact("f", [self.ev("e1", "A"), self.ev("e2", "B")]), 1)
        with self.s.tx("t", "инженер"):
            F.add_text_block(self.s, {"key": "tb", "doc": DOC, "page": 1, "zone": "Z", "text_raw": "ЛСЭ-777",
                                      "method": "ocr", "reader_run": "A"})
        with self.assertRaisesRegex(PtoError, "один инструмент"):
            with self.s.tx("t", "читатель"):
                P.confirm(self.s, {"text_block": "tb", "reader_run": "B"}, "читатель")

    def test_same_run_two_evidence_not_F2(self):
        self.reg("A", "pdf-text", "текстовый_слой", [self.blk(), self.blk(field="п")])
        self.assertEqual(self.fact("f", [self.ev("e1", "A"), self.ev("e2", "A")]), 1)

    def test_two_ocr_tools_same_image_not_F2(self):
        self.reg("A", "ocr-alpha", "ocr", [self.blk()])
        self.reg("B", "ocr-beta", "ocr", [self.blk()])
        self.assertEqual(self.fact("f", [self.ev("e1", "A"), self.ev("e2", "B")]), 1)

    def test_different_places_not_F2(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(zone="Z1")])
        self.reg("O", "image-ocr", "ocr", [self.blk(zone="Z2")])
        self.assertEqual(self.fact("f", [self.ev("e1", "L", zone="Z1"), self.ev("e2", "O", zone="Z2")]), 1)

    def test_model_reading_is_agent_F1(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk()])
        self.reg("V", "vision-model", "визуально_модель", [self.blk()])
        self.ev("e2", "V")
        self.assertEqual(self.s.one("SELECT source FROM evidence WHERE key='e2'")["source"], "agent")
        self.assertEqual(self.fact("f", [self.ev("e1", "L"), "e2"]), 1)
        self.reg("B", "vision-model-blind", "визуально_модель_слепое", [self.blk()])
        self.assertEqual(self.fact("f2", [self.ev("e3", "B"), "e1"]), 1, "слепое чтение моделью — не в P0.2.1")

    def test_model_declared_as_ocr_rejected(self):
        for tool in ("Claude vision", "GPT-4o", "llm-reader", "нейросеть-OCR"):
            with self.assertRaisesRegex(PtoError, "модель"):
                self.reg("M" + str(len(tool)), tool, "ocr", [self.blk()])

    def test_agent_launched_run_is_agent(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk()])
        self.reg("A", "some-ocr", "ocr", [self.blk()], launched="агент")
        self.assertEqual(P.run_by_key(self.s, "A")["kind"], "model")
        self.assertEqual(self.fact("f", [self.ev("e1", "L"), self.ev("e2", "A")]), 1)

    def test_disagreeing_image_read_recorded_F1(self):
        self.layer_and_ocr(ocr_text="ЛСЭ-771")
        with self.s.tx("t", "инженер"):
            F.add_text_block(self.s, {"key": "tb", "doc": DOC, "page": 1, "zone": "Z", "text_raw": "ЛСЭ-777",
                                      "method": "текстовый_слой", "reader_run": "L"})
        with self.s.tx("t", "читатель"):
            agrees, Fb = P.confirm(self.s, {"text_block": "tb", "reader_run": "O"}, "читатель")
        self.assertEqual((agrees, Fb), (0, 1))
        self.assertIn("ЧТЕНИЯ_РАСХОДЯТСЯ", self.s.one("SELECT flags_json FROM text_block WHERE key='tb'")["flags_json"])

    def test_copy_of_output_not_independent_in_stored_data(self):
        """Защита в глубину: если в базе у двух запусков одинаковый вывод (копия одного чтения) — не F2."""
        self.layer_and_ocr()
        self.assertEqual(self.fact("f", [self.ev("e1", "L"), self.ev("e2", "O")]), 2)
        con = sqlite3.connect(str(self.c.case / "pto.db"))
        con.execute("UPDATE reader_run SET output_sha256=(SELECT output_sha256 FROM reader_run WHERE key='L') WHERE key='O'")
        con.commit()
        con.close()
        ids = json.loads(self.s.one("SELECT evidence_json FROM fact WHERE key='f'")["evidence_json"])
        self.assertEqual(F.compute_F(self.s, "ЛСЭ-777", "code", ids, [], self.s.one(
            "SELECT docversion_id FROM fact WHERE key='f'")["docversion_id"], "")[0], 1)
        self.assertFalse(self.s.verify_log()["состояние_совпадает_с_журналом"])

    def test_p01_manifest_without_reader_runs_gives_no_F2_and_no_section1(self):
        """Тот же синтетический комплект P0.1 БЕЗ запусков читателей: метаданные (методы, отметки видимости) не
        поднимают ни один факт выше F1, и ни одно замечание не допускается в раздел 1 02."""
        c = H.Case()
        try:
            c.intake()
            c.load(CC.build(), adapt=False)
            c.load(CC.SECOND_READING, adapt=False)
            self.assertEqual(c.s.one("SELECT MAX(F) m FROM fact")["m"], 1)
            self.assertEqual(c.s.one("SELECT MAX(F) m FROM text_block")["m"], 1)
            c.cross()
            c.rules()
            c.agents()
            data = c.export()
            self.assertEqual([i["ID"] for i in data["замечания"] if i["раздел_02"] == 1], [])
            self.assertEqual({e["source"] for e in c.s.q("SELECT source FROM evidence")}, {"agent"})
        finally:
            c.close()


# ---------- 2. метаданные не повышают уровень; привязка доказательства ----------

class P2_Binding(Base):
    def test_declared_metadata_rejected_or_ignored(self):
        with self.assertRaisesRegex(PtoError, "заявленный источник"):
            with self.s.tx("t", "инженер"):
                F.add_evidence(self.s, {"key": "x1", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "ЛСЭ-777",
                                        "method": "ocr", "source": "reader"})
        with self.assertRaisesRegex(PtoError, "заявленный источник"):
            with self.s.tx("t", "инженер"):
                F.add_evidence(self.s, {"key": "x2", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "ЛСЭ-777",
                                        "method": "ocr", "source": "human"})
        with self.assertRaisesRegex(PtoError, "ставит только ядро"):
            with self.s.tx("t", "инженер"):
                F.add_text_block(self.s, {"key": "x3", "doc": DOC, "page": 1, "zone": "Z", "text_raw": "a",
                                          "method": "ocr", "flags": ["ЧТЕНИЯ_РАСХОДЯТСЯ"]})
        with self.assertRaisesRegex(PtoError, "человек"):
            with self.s.tx("t", "инженер"):
                F.add_text_block(self.s, {"key": "x4", "doc": DOC, "page": 1, "zone": "Z", "text_raw": "a",
                                          "method": "человек"})
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk()])
        self.assertEqual(self.fact("f", [self.ev("e1", "L")], F=3), 1, "заявленный F только понижает")
        with self.s.tx("t", "инженер"):  # без запуска — источник agent, F1
            F.add_evidence(self.s, {"key": "x5", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "ЛСЭ-777",
                                    "method": "ocr"})
        self.assertEqual(self.fact("f2", ["e1", "x5"]), 1)

    def test_input_sha_must_match_inventory_and_disk(self):
        with self.assertRaisesRegex(PtoError, "другим файлом"):
            self.reg("A", "pdf-text", "текстовый_слой", [self.blk()], declared_sha=sha(self.c.obj / RD))
        with self.assertRaisesRegex(PtoError, "input_sha256"):
            self.reg("B", "pdf-text", "текстовый_слой", [self.blk()], out_sha="0" * 64)
        with self.assertRaisesRegex(PtoError, "инструмент в выводе"):
            self.reg("C", "pdf-text", "текстовый_слой", [self.blk()], out_tool="other-tool")
        (self.c.obj / PDF).write_bytes(b"%PDF-1.4 changed after intake\n")
        with self.assertRaisesRegex(PtoError, "на диске отличается"):
            d = {"key": "D", "tool": "pdf-text", "method": "текстовый_слой", "file": PDF, "launched_by": "читатель",
                 "input_sha256": self.s.one("SELECT f.sha256 FROM fversion f JOIN source s ON s.current_fversion=f.id "
                                            "WHERE s.rel_path=?", (PDF,))["sha256"], "output": "нет"}
            with self.s.tx("t", "читатель"):
                P.register_run(self.s, d, "читатель", self.c.case)
        self.assertEqual(self.s.one("SELECT COUNT(*) n FROM reader_run WHERE key IN ('A','B','C','D')")["n"], 0)

    def test_run_of_other_file_rejected_for_document(self):
        self.reg("R", "pdf-text", "текстовый_слой", [self.blk(pf=1)], file=RD)
        with self.assertRaisesRegex(PtoError, "другим файлом"):
            self.ev("e", "R")

    def test_place_quote_and_field_must_match_output(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk(field="п3.материал")])
        for kw in ({"quote": "ЛСЭ-778"}, {"zone": "Y"}, {"page": 2}, {"field_path": "п4"}):
            with self.assertRaises(PtoError, msg=str(kw)):
                self.ev("e" + str(kw), "L", **kw)
        self.ev("ok", "L", field_path="п3.материал.марка")
        with self.assertRaises(PtoError):  # факт другого поля не принимает доказательство
            self.fact("f", ["ok"], field_path="п7")

    def test_binding_recorded_and_exported(self):
        self.layer_and_ocr()
        self.fact("f", [self.ev("e1", "L", field_path="п3"), self.ev("e2", "O")], field_path="п3")
        e = self.s.one("SELECT * FROM evidence WHERE key='e1'")
        run = P.run_by_key(self.s, "L")
        fv = self.s.get("fversion", run["input_fversion_id"])
        self.assertEqual(e["source"], f"reader:{run['id']}")
        self.assertEqual((e["reader_run_id"], e["input_sha256"], e["field_path"]), (run["id"], fv["sha256"], "п3"))
        self.assertTrue(e["reader_block_id"].startswith(run["id"] + "#"))
        self.assertEqual(e["binding_sha"], P.binding_sha(self.s, e))
        self.assertEqual(sha(self.c.case / run["output_path"]), run["output_sha256"])
        view = E._facts_view(self.s, [self.s.one("SELECT id FROM fact WHERE key='f'")["id"]])[0]["доказательства"]
        self.assertEqual({v["запуск_читателя"] for v in view}, {run["id"], P.run_by_key(self.s, "O")["id"]})
        self.assertTrue(all(v["sha_входа"] == fv["sha256"] and v["отпечаток_привязки"] for v in view))
        self.assertTrue(P.verify(self.s)["происхождение_подтверждено"])

    def test_tampered_evidence_ignored_and_detected(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk()])
        self.ev("e1", "L")
        with self.s.tx("t", "инженер"):
            F.add_evidence(self.s, {"key": "x", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "ЛСЭ-777",
                                    "method": "ocr"})
        con = sqlite3.connect(str(self.c.case / "pto.db"))
        rr = self.s.one("SELECT id FROM reader_run WHERE key='L'")["id"]
        con.execute("UPDATE evidence SET source='reader:RR-9999', reader_run_id=? WHERE key='x'", (rr,))
        con.commit()
        con.close()
        ids = [self.s.one("SELECT id FROM evidence WHERE key=?", (k,))["id"] for k in ("e1", "x")]
        dv = self.s.one("SELECT docversion_id FROM evidence WHERE key='e1'")["docversion_id"]
        self.assertEqual(F.compute_F(self.s, "ЛСЭ-777", "code", ids, [], dv, "")[0], 1)
        rep = P.verify(self.s)
        self.assertFalse(rep["происхождение_подтверждено"])
        self.assertTrue(any(x.startswith("x:") for x in rep["ошибки"]))
        self.assertFalse(self.s.verify_log()["целостность_подтверждена"])

    def test_tampered_output_copy_detected(self):
        self.reg("L", "pdf-text", "текстовый_слой", [self.blk()])
        p = self.c.case / P.run_by_key(self.s, "L")["output_path"]
        p.write_text(p.read_text(encoding="utf-8").replace("ЛСЭ-777", "ЛСЭ-778"), encoding="utf-8")
        self.assertIn("копия вывода изменена", " ".join(P.verify(self.s)["ошибки"]))

    def test_native_file_single_run_F2_only_for_office_files(self):
        self.reg("X", "office-xml", "xlsx_родной", [self.blk(pf=None)], file=XLSX)
        self.assertEqual(self.fact("f", [self.ev("e", "X", page=None, doc="СМЕТА")], doc="СМЕТА"), 2)
        with self.assertRaisesRegex(PtoError, "допустим только"):
            self.reg("Y", "office-xml", "docx_родной", [self.blk()])

    def test_human_check_only_by_engineer(self):
        with self.assertRaisesRegex(PtoError, "роль"):
            with self.s.tx("t", "инженер"):
                F.add_evidence(self.s, {"key": "h1", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "ЛСЭ-777",
                                        "method": "человек", "verified_by": "критик"})
        with self.s.tx("t", "инженер"):
            F.add_evidence(self.s, {"key": "h2", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "ЛСЭ-777",
                                    "method": "человек", "verified_by": "инженер ПТО"})
        self.assertEqual(self.fact("f", ["h2"]), 3)
        with self.s.tx("t", "инженер"):
            RL.revoke(self.s, "инженер", "инженер ПТО", "проверка отзыва")
        res = FI.recompute_levels(self.s, "инженер")
        self.assertIn("f: F3→F0", res["понижено"])


# ---------- 3. роли проверяются ядром ----------

class P3_Roles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = H.Case()
        cls.c.full(second_reading=True)
        cls.s = cls.c.s
        cls.iid = cls.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]

    @classmethod
    def tearDownClass(cls):
        cls.c.close()

    def test_review_only_critic(self):
        for who in ("инженер", "агент", "читатель", "неизвестный", "система"):
            with self.assertRaisesRegex(PtoError, "критик", msg=who):
                FI.review(self.s, self.iid, who, "НЕ_ОПРОВЕРГНУТО", "проверено")
        FI.review(self.s, self.iid, "критик", "НЕ_ОПРОВЕРГНУТО", "проверено")

    def test_decision_and_issue_management_only_engineer(self):
        for who in ("критик", "агент", "читатель", "неизвестный"):
            with self.assertRaisesRegex(PtoError, "инженер", msg=who):
                FI.decide(self.s, self.iid, who, "ПОДТВЕРЖДЕНО", "сверено", "01.11.2026")
            with self.assertRaisesRegex(PtoError, "инженер"):
                FI.merge(self.s, self.iid, self.iid, who, "x")
            with self.assertRaisesRegex(PtoError, "инженер"):
                FI.split(self.s, self.iid, ["OBS"], who, "x")
            with self.assertRaisesRegex(PtoError, "инженер"):
                FI.resolve_queue(self.s, "Q", "new", who, "x")
            with self.assertRaisesRegex(PtoError, "инженер"):
                FI.recompute_levels(self.s, who)
        self.assertEqual(self.s.one("SELECT COUNT(*) n FROM decision WHERE actor!='инженер'")["n"], 0)

    def test_load_propose_register_by_role(self):
        for who in ("агент", "критик"):
            with self.assertRaisesRegex(PtoError, "загрузка манифеста"):
                M.load(self.s, {"subjects": [{"key": "x"}]}, who)
        for who in ("критик", "читатель"):
            with self.assertRaisesRegex(PtoError, "предложение"):
                FI.submit_agent_proposals(self.s, CC.AGENT_PROPOSALS[:1], who)
        for who in ("агент", "критик"):
            with self.assertRaisesRegex(PtoError, "читателя или инженера"):
                with self.s.tx("t", who):
                    P.register_run(self.s, {"key": "r-" + who, "method": "ocr", "tool": "t", "file": PDF}, who)
        with self.assertRaisesRegex(PtoError, "опись"):
            H.I.intake(self.s, "критик")

    def test_reader_loads_only_readings(self):
        for m in ({"facts": [{"key": "x"}]}, {"approval_scope": [{"subject": "лоток_фасад", "complete": True,
                                                                 "confirmed_by": "инженер"}]},
                  {"vocab": [{"attribute": "материал", "canonical": "ПЭ"}]},
                  {"evidence": [{"key": "h", "doc": DOC, "page": 1, "zone": "Z", "quote_raw": "x", "method": "человек",
                                 "verified_by": "инженер"}]}):
            with self.assertRaisesRegex(PtoError, "читател", msg=str(m)):
                M.load(self.s, m, "читатель")
        rid, cnt = M.load(self.s, {"evidence": [{"key": "rd-only", "doc": DOC, "page": 1, "zone": "Z",
                                                 "quote_raw": "x", "method": "ocr"}]}, "читатель")
        self.assertEqual(cnt["evidence"], 1)

    def test_approval_scope_confirmed_only_by_engineer(self):
        with self.assertRaisesRegex(PtoError, "инженера"):
            with self.s.tx("t", "инженер"):
                B.set_approval_scope(self.s, {"subject": "лоток_фасад", "complete": True, "confirmed_by": "критик"})


class P3_RoleAdmin(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.s = self.c.s

    def tearDown(self):
        self.c.close()

    def assign(self, by, who, role, reason="основание"):
        with self.s.tx("role", by):
            return RL.assign(self.s, by, who, role, reason)

    def test_assignment_rules(self):
        with self.assertRaisesRegex(PtoError, "инженер"):
            self.assign("критик", "новый", "critic")
        with self.assertRaisesRegex(PtoError, "уже имеет роль критик"):
            self.assign("инженер", "критик", "critic")
        with self.assertRaisesRegex(PtoError, "одна действующая роль"):
            self.assign("инженер", "критик", "engineer")
        with self.assertRaisesRegex(PtoError, "зарезервировано"):
            self.assign("инженер", "система", "critic")
        with self.assertRaisesRegex(PtoError, "без основания"):
            self.assign("инженер", "новый", "critic", reason=" ")
        with self.assertRaisesRegex(PtoError, "роль «boss»"):
            self.assign("инженер", "новый", "boss")
        with self.assertRaisesRegex(PtoError, "последнего инженера"):
            with self.s.tx("r", "инженер"):
                RL.revoke(self.s, "инженер", "инженер ПТО", "x")
                RL.revoke(self.s, "инженер", "инженер", "x")
        self.assertEqual(RL.role_of(self.s, "инженер ПТО"), "engineer", "транзакция отменена целиком")

    def test_revoked_critic_cannot_review_and_journal_replays_roles(self):
        self.c.full()
        iid = self.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]
        with self.s.tx("r", "инженер"):
            RL.revoke(self.s, "инженер", "критик", "замена критика")
        with self.assertRaisesRegex(PtoError, "критик"):
            FI.review(self.s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "x")
        self.assign("инженер", "критик", "critic", "возвращён")
        FI.review(self.s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "проверено")
        self.assertTrue(self.s.verify_log()["целостность_подтверждена"])
        kinds = {e["kind"] for e in self.s.q("SELECT kind FROM event")}
        self.assertTrue({"case.init", "role", "r"} <= kinds)

    def test_cli_roles_and_not_authentication(self):
        tmp = Path(tempfile.mkdtemp(prefix="pto14_cli_"))
        try:
            obj, case = tmp / "объект", tmp / "проверка"
            CC.write_files(obj)
            code, out, err = H.cli("init-case", "--case", case, "--object-root", obj, "--prefix", "T",
                                   "--engineer", "Иванов", "--role", "critic=Петров")
            self.assertEqual(code, 0, err)
            code, out, err = H.cli("add-role", "--case", case, "--actor", "Петров", "--who", "Сидоров",
                                   "--role", "agent", "--reason", "x")
            self.assertEqual(code, 2)
            self.assertIn("инженер", err)
            code, out, err = H.cli("add-role", "--case", case, "--actor", "Иванов", "--who", "Сидоров",
                                   "--role", "agent", "--reason", "подагент")
            self.assertEqual(code, 0, err)
            self.assertIn("не аутентификация", out)
            code, out, err = H.cli("intake", "--case", case, "--actor", "Сидоров")
            self.assertEqual(code, 2)
            code, out, err = H.cli("roles", "--case", case)
            self.assertEqual([(r["actor"], r["role"]) for r in json.loads(out)["роли"]],
                             [("Иванов", "engineer"), ("Петров", "critic"), ("Сидоров", "agent")])
            self.assertIn("НЕ АУТЕНТИФИКАЦИЯ", RL.__doc__)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------- 4. миграция схемы 3 → 4 ----------

class P4_Migration(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pto14_mig_"))
        self.case = self.tmp / "проверка"
        self.case.mkdir()
        for n in ("pto.db", "anchors.log"):
            shutil.copyfile(FIXTURE / n, self.case / n)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fixture_made_by_p01_final(self):
        info = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))
        self.assertEqual(info["тег"], "p0.1-final")
        for n, h in info["файлы"].items():
            self.assertEqual(sha(FIXTURE / n), h, n)

    def test_v3_open_refused_without_changes(self):
        before = sha(self.case / "pto.db")
        with self.assertRaisesRegex(PtoError, "migrate-schema"):
            Store.open(self.case)
        self.assertEqual(sha(self.case / "pto.db"), before)
        con = sqlite3.connect(str(self.case / "pto.db"))
        self.assertIsNone(con.execute("SELECT name FROM sqlite_master WHERE name='role'").fetchone())
        con.close()

    def test_migration_preserves_events_ids_decisions_and_results(self):
        old = sqlite3.connect(str(FIXTURE / "pto.db"))
        old_events = old.execute("SELECT seq, ts, actor, kind, payload, prev_hash, hash FROM event ORDER BY seq").fetchall()
        old_rows = {t: old.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()
                    for t in ("review", "decision", "issue", "observation", "issue_alias", "fact", "run")}
        old.close()
        rep = MG.migrate(self.case, "инженер")
        self.assertEqual((rep["событий_до"], rep["событий_после"]), (len(old_events), len(old_events) + 1))
        self.assertEqual(sha(self.case / "pto.v3.bak.db"), sha(FIXTURE / "pto.db"))
        s = Store.open(self.case)
        try:
            self.assertTrue(s.verify_log()["целостность_подтверждена"])
            new_events = s.con.execute("SELECT seq, ts, actor, kind, payload, prev_hash, hash FROM event ORDER BY seq").fetchall()
            self.assertEqual([tuple(r) for r in new_events[:len(old_events)]], [tuple(r) for r in old_events])
            self.assertEqual(new_events[-1][3], f"schema.migrate_3_{SCHEMA_VERSION}")  # P0.2.2: 3 → 5 одним событием
            for t, rows in old_rows.items():
                n = len(rows[0]) if rows else 0
                cur = [tuple(r)[:n] for r in s.con.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()]
                self.assertEqual(cur, [tuple(r) for r in rows], t)
            self.assertEqual(s.meta("schema_version"), str(SCHEMA_VERSION))
            self.assertEqual(RL.role_of(s, "инженер"), "engineer")
            self.assertTrue(rep["факты_F2_и_выше_без_подтверждённого_происхождения"])
            self.assertEqual(rep["участники_прежних_Review"], ["критик"])
            old_exp = {i["ID"]: i for i in json.loads((FIXTURE / "export_v3.json").read_text(encoding="utf-8"))["замечания"]}
            new_exp = {i["ID"]: i for i in E.build(s)["замечания"]}
            self.assertEqual(sorted(new_exp), sorted(old_exp))
            for k in ("класс", "статус", "приоритет", "правило"):
                self.assertEqual({i: x.get(k) for i, x in new_exp.items()}, {i: x.get(k) for i, x in old_exp.items()}, k)
            # допуск в 02 вычисляется по правилам P0.2.1: цитата, «подтверждённая» в P0.1 парой модель + OCR без
            # зарегистрированных запусков, больше не считается подтверждённой — такие замечания выходят из раздела 1
            lost = sorted(i for i in old_exp if old_exp[i]["раздел_02"] != new_exp[i]["раздел_02"])
            self.assertEqual(lost, rep["вышли_из_раздела_1_по_происхождению"])
            self.assertTrue(lost)
            for i in lost:
                self.assertEqual((old_exp[i]["раздел_02"], new_exp[i]["раздел_02"]), (1, None))
                self.assertIn("цитата не подтверждена", " ".join(new_exp[i]["причины_недопуска"]))
            self.assertEqual(s.one("SELECT COUNT(*) n FROM decision")["n"], 1)
            # продолжение работы: роли, пересчёт по происхождению, журнал цел
            with s.tx("role", "инженер"):
                RL.assign(s, "инженер", "критик", "critic", "критик прежних Review")
            res = FI.recompute_levels(s, "инженер")
            self.assertEqual(s.one("SELECT MAX(F) m FROM fact")["m"], 1)
            self.assertGreater(res["замечаний_переоценено"], 0)
            self.assertEqual([i["ID"] for i in E.build(s)["замечания"] if i["раздел_02"] == 1], [])
            self.assertTrue(s.verify_log()["целостность_подтверждена"])
            self.assertTrue(P.verify(s)["происхождение_подтверждено"])
        finally:
            s.close()

    def test_tampered_v3_journal_refused(self):
        con = sqlite3.connect(str(self.case / "pto.db"))
        p = con.execute("SELECT payload FROM event WHERE seq=3").fetchone()[0]
        con.execute("UPDATE event SET payload=? WHERE seq=3", (p.replace("АОСР", "АОCР", 1),))
        con.commit()
        con.close()
        before = sha(self.case / "pto.db")
        with self.assertRaisesRegex(PtoError, "целостности"):
            MG.migrate(self.case, "инженер")
        self.assertEqual(sha(self.case / "pto.db"), before)
        self.assertFalse((self.case / "pto.v3.bak.db").exists())

    def test_repeat_and_unsupported_versions_refused(self):
        MG.migrate(self.case, "инженер")
        with self.assertRaisesRegex(PtoError, f"уже в схеме {SCHEMA_VERSION}"):
            MG.migrate(self.case, "инженер")
        con = sqlite3.connect(str(self.case / "pto.v3.bak.db"))
        con.execute("UPDATE meta SET value='2' WHERE id='schema_version'")
        con.commit()
        con.close()
        other = self.tmp / "v2"
        other.mkdir()
        shutil.copyfile(self.case / "pto.v3.bak.db", other / "pto.db")
        with self.assertRaisesRegex(PtoError, "только из схемы 3"):  # P0.2.2n: «3, 4 или 5»
            MG.migrate(other, "инженер")

    def test_cli_migrate(self):
        code, out, err = H.cli("migrate-schema", "--case", self.case, "--engineer", "инженер")
        self.assertEqual(code, 0, err)
        code, out, err = H.cli("verify-log", "--case", self.case)
        self.assertEqual(code, 0, err)
        # до пересчёта уровни F блоков не соответствуют происхождению — проверка сообщает о нарушении (код 1)
        code, out, err = H.cli("verify-provenance", "--case", self.case)
        self.assertEqual(code, 1, err)
        self.assertIn("не соответствует происхождению", out)
        code, out, err = H.cli("recompute-levels", "--case", self.case, "--actor", "критик")
        self.assertEqual(code, 2)
        code, out, err = H.cli("recompute-levels", "--case", self.case)
        self.assertEqual(code, 0, err)
        code, out, err = H.cli("verify-provenance", "--case", self.case)
        self.assertEqual(code, 0, err)


# ---------- 5. ZIP с кириллическими именами ----------

class P5_ZipCyrillic(unittest.TestCase):
    NAMES = {"Акт_АОСР-4.pdf": b"%PDF a", "Исполнительная документация/Сертификат №5.pdf": b"%PDF b",
             "ascii/readme.txt": b"r", "Ёлка й Щ ъ/файл.txt": b"\xd0\x81"}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pto14_zip_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_utf8_flag_and_roundtrip(self):
        zp = self.tmp / "архив.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for n, b in self.NAMES.items():
                z.writestr(n, b)
        self.assertEqual(ziputil.utf8_flags_ok(zp), [])
        got = ziputil.safe_extract(zp, self.tmp / "распаковка")
        self.assertEqual(sorted(got), sorted(self.NAMES))
        for n, b in self.NAMES.items():
            self.assertEqual(got[n].read_bytes(), b)

    def test_cp866_names_without_flag(self):
        class CP866(zipfile.ZipInfo):
            def _encodeFilenameFlags(self):
                return self.filename.encode("cp866"), self.flag_bits & ~ziputil.UTF8_FLAG
        zp = self.tmp / "explorer.zip"
        with zipfile.ZipFile(zp, "w") as z:
            for n, b in self.NAMES.items():
                z.writestr(CP866(n), b)
        with zipfile.ZipFile(zp) as z:
            plain = sorted(z.namelist())
        self.assertNotEqual(plain, sorted(self.NAMES), "стандартная распаковка искажает имена CP866")
        self.assertTrue(ziputil.utf8_flags_ok(zp))
        got = ziputil.safe_extract(zp, self.tmp / "р")
        self.assertEqual(sorted(got), sorted(self.NAMES))

    def test_unsafe_names_rejected_nothing_extracted(self):
        for bad in ("../вне.txt", "/абс.txt", "C:/диск.txt", "a/../../b.txt"):
            zp = self.tmp / "bad.zip"
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("норм.txt", b"x")
                z.writestr(bad, b"y")
            dest = self.tmp / "d"
            with self.assertRaises(ValueError, msg=bad):
                ziputil.safe_extract(zp, dest)
            self.assertFalse(dest.exists() and any(dest.iterdir()))

    def test_project_has_cyrillic_names_for_zip_check(self):
        sys.path.insert(0, str(H.ROOT / "tools"))
        import build_zip
        rels = [p.relative_to(H.ROOT).as_posix() for p in build_zip.files()]
        self.assertTrue(any(not r.isascii() for r in rels))


if __name__ == "__main__":
    unittest.main()
