"""Приёмочные тесты этапа P0.1 (T-01…T-22; T-23 — tools/run_t23.py). Все данные синтетические.
Успех этих тестов означает работоспособность механизмов ядра на искусственных данных и НЕ означает
подтверждённой точности проверки реальной исполнительной документации."""
import copy, json, sqlite3, unittest
from pathlib import Path
import helpers as H
from helpers import CC
from pto_core import gates as G, findings as FI, crosscheck as X, rules as R, scoring as S, basis as B
from pto_core import coverage as COV, intake as I, facts as F
from pto_core.util import PtoError


def by_rule(c, rule, **kw):
    return c.issues(rule=rule, **kw)


class T01_Immutability(unittest.TestCase):
    """T-01: SHA-256 входов до и после каждой команды совпадают; вывод внутри исходной папки отклоняется."""

    def test_cli_commands_do_not_touch_inputs(self):
        c = H.Case()
        try:
            c.s.close()
            import shutil
            shutil.rmtree(c.case)
            data = c.tmp / "манифесты"
            CC.dump(data)
            before = H.tree_sha(c.obj)
            data_before = H.tree_sha(data)
            steps = [("init-case", "--case", c.case, "--object-root", c.obj, "--prefix", "PTO-TEST"),
                     ("intake", "--case", c.case),
                     ("load", "--case", c.case, "--manifest", data / "control_manifest.json"),
                     ("crosscheck", "--case", c.case), ("run-rules", "--case", c.case),
                     ("propose-issue", "--case", c.case, "--json", data / "control_agent_proposals.json"),
                     ("load", "--case", c.case, "--manifest", data / "control_second_reading.json"),
                     ("crosscheck", "--case", c.case),
                     ("export", "--case", c.case, "--out", c.out),
                     ("verify-immutability", "--case", c.case), ("verify-log", "--case", c.case),
                     ("score", "--export", c.out / "04_Свод_замечаний.json", "--gold", data / "gold_synthetic.json")]
            for st in steps:
                code, out, err = H.cli(*st)
                self.assertEqual(code, 0, f"{st[0]}: {err}")
                self.assertEqual(H.tree_sha(c.obj), before, f"исходники изменились после {st[0]}")
                self.assertEqual(H.tree_sha(data), data_before, f"манифесты изменились после {st[0]}")
            # вывод внутри исходной папки — отказ, ничего не записано
            bad = c.obj / "результаты"
            code, out, err = H.cli("export", "--case", c.case, "--out", bad)
            self.assertEqual(code, 2)
            self.assertIn("внутри исходной папки", err)
            self.assertFalse(bad.exists())
            self.assertEqual(H.tree_sha(c.obj), before)
            # папка проверки внутри исходной — отказ
            code, out, err = H.cli("init-case", "--case", c.obj / "case2", "--object-root", c.obj, "--prefix", "PTO-TEST")
            self.assertEqual(code, 2)
            self.assertFalse((c.obj / "case2").exists())
            # исходная папка внутри папки проверки — отказ
            code, out, err = H.cli("init-case", "--case", c.tmp, "--object-root", c.obj, "--prefix", "PTO-TEST")
            self.assertEqual(code, 2)
        finally:
            c.close()


class T02_IntakeIdempotent(unittest.TestCase):
    def test_second_intake_only_run_event(self):
        c = H.Case()
        try:
            _, st1 = c.intake()
            ev1 = c.s.one("SELECT COUNT(*) n FROM event")["n"]
            fv1 = c.s.q("SELECT * FROM fversion ORDER BY id")
            _, st2 = c.intake()
            ev2 = c.s.one("SELECT COUNT(*) n FROM event")["n"]
            self.assertEqual(ev2, ev1 + 1)
            last = json.loads(c.s.one("SELECT payload FROM event ORDER BY seq DESC LIMIT 1")["payload"])["ops"]
            self.assertTrue(all(o["table"] in ("run", "meta") for o in last), last)
            self.assertEqual(st2["без_изменений"], len(CC.FILES))
            self.assertEqual(st2["новых_файлов"] + st2["новых_версий"], 0)
            self.assertEqual(c.s.q("SELECT * FROM fversion ORDER BY id"), fv1)
        finally:
            c.close()


class T03_NewFileVersion(unittest.TestCase):
    def test_new_version_same_lineage_old_kept(self):
        c = H.Case()
        try:
            c.intake()
            c.load(CC.build())
            rel = "03_ИД/Комплект_синт.pdf"
            src = c.s.one("SELECT * FROM source WHERE rel_path=?", (rel,))
            old_fv = src["current_fversion"]
            (c.obj / rel).write_bytes(b"%PDF-1.4 synthetic combined ID v2 (corrected act 4)\n")
            _, st = c.intake()
            self.assertEqual(st["новых_версий"], 1)
            src2 = c.s.one("SELECT * FROM source WHERE rel_path=?", (rel,))
            self.assertNotEqual(src2["current_fversion"], old_fv)
            self.assertEqual(c.s.get("fversion", old_fv)["status"], "заменена")
            self.assertEqual(c.s.get("fversion", src2["current_fversion"])["supersedes"], old_fv)
            doc = c.s.one("SELECT * FROM document WHERE lineage_key='АОСР-4'")
            dv1 = doc["current_dv"]
            with c.s.tx("t", "тест"):
                dv2, changed = I.link_version(c.s, "АОСР-4", rel, 8, 9, "fp:АОСР-4:v2")
            self.assertTrue(changed)
            doc2 = c.s.one("SELECT * FROM document WHERE lineage_key='АОСР-4'")
            self.assertEqual(doc2["id"], doc["id"])
            self.assertEqual(c.s.get("docversion", dv2)["vno"], 2)
            self.assertEqual(c.s.get("docversion", dv2)["supersedes"], dv1)
            self.assertIsNotNone(c.s.get("docversion", dv1))
        finally:
            c.close()


def _base(c):
    c.intake()
    c.load(CC.build())


def _prop(kind, facts, **kw):
    p = {"rule": "MANUAL_T", "kind": kind, "anchor": {"rule": "MANUAL_T", "lineages": ["АОСР-4"], "field": "x",
                                                      "subject": "", "attribute": "", "ctx": ""},
         "facts": facts, "evidence": [], "text_blocks": [], "basis_id": None, "conclusion": "C-det",
         "priority": "техническое", "audience": "подрядчик", "title": "т", "question": "", "fix_text": "",
         "fix_values": [], "notes": [], "docversions": []}
    p.update(kw)
    return p


def fid(c, key):
    return c.s.one("SELECT id FROM fact WHERE key=?", (key,))["id"]


class T04_Gates(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        _base(self.c)

    def tearDown(self):
        self.c.close()

    def test_F1_not_above_question(self):
        k, why = G.evaluate(self.c.s, _prop("discrepancy", [fid(self.c, "a3-decl"), fid(self.c, "decl-no")]))
        self.assertEqual(k, "ВОПРОС")
        self.assertTrue(any("F1" in w for w in why))

    def _reviewed_violation(self, rule, basis):
        """Нарушение предлагает агент (C1); C2 появляется только после записи Review (P0.1-FIX, D05)."""
        s = self.c.s
        FI.submit_agent_proposals(s, [{"rule": rule, "kind": "violation", "docs": ["АОСР-6", "СЕРТ-КАБЕЛЬ"], "field": "п6",
                                       "subject": "кабель_КЛ1", "attribute": "нд", "facts": ["a6-nd", "cab-nd"],
                                       "basis": basis, "conclusion": "C2", "title": "нд не по сертификату"}], "агент")
        iid = s.one("SELECT id FROM issue WHERE rule=?", (rule,))["id"]
        before = s.get("issue", iid)["klass"]
        FI.review(s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "акт и сертификат различаются")
        return before, s.get("issue", iid)

    def test_violation_requires_B3(self):
        before, iss = self._reviewed_violation("AGENT_T_B1", "ГОСТ-31996")
        self.assertEqual(before, "ВОПРОС")  # заявленный агентом C2 не принят
        self.assertNotEqual(iss["klass"], "НАРУШЕНИЕ")
        self.assertEqual(iss["klass"], "РАСХОЖДЕНИЕ")  # различие доказано, нарушение — нет
        self.assertTrue(any("B1" in w for w in json.loads(iss["reasons_json"])))

    def test_violation_positive(self):
        s = self.c.s
        with s.tx("t", "тест"):
            B.add_basis(s, {"key": "Б3", "kind": "договор", "B": 3, "quote": "п. 5.1 …", "confirmed_by": "инженер ПТО"})
            B.set_approval_scope(s, {"subject": "кабель_КЛ1", "complete": True, "confirmed_by": "инженер ПТО",
                                     "confirmed_date": "28.10.2026"})
        before, iss = self._reviewed_violation("AGENT_T_B3", "Б3")
        self.assertEqual(before, "ВОПРОС")
        self.assertEqual(iss["klass"], "НАРУШЕНИЕ")

    def test_L1_question(self):
        s = self.c.s
        with s.tx("t", "тест"):
            F.add_fact(s, {"key": "l1", "doc": "АОСР-6", "subject": "кабель_КЛ1", "attribute": "нд",
                           "value_raw": "ГОСТ 31995-2013", "evidence": ["ev-a6-nd"], "link_level": 2,
                           "link_basis": "похоже по смыслу"})
        f = s.get("fact", fid(self.c, "l1"))
        self.assertEqual(f["link_level"], 1)  # L2 без допустимого основания понижен
        self.assertIn("L2_БЕЗ_ОСНОВАНИЯ_ПОНИЖЕНО", f["flags_json"])
        k, why = G.evaluate(s, _prop("discrepancy", [f["id"], fid(self.c, "cab-nd")]))
        self.assertEqual(k, "ВОПРОС")
        self.assertTrue(any("L1" in w for w in why))

    def test_layer_mismatch_excluded(self):
        s = self.c.s
        with s.tx("t", "тест"):
            F.add_text_block(s, {"key": "tb-mm", "doc": "АОСР-6", "page": 1, "zone": "п6", "text_raw": "ГОСТ 31996-2012",
                                 "method": "текстовый_слой", "flags": ["LAYER_MISMATCH"]})
            F.add_evidence(s, {"key": "ev-mm", "doc": "АОСР-6", "page": 1, "zone": "п6", "quote_raw": "ГОСТ 31996-2012",
                               "method": "текстовый_слой", "text_block": "tb-mm"})
            F.add_fact(s, {"key": "mm", "doc": "АОСР-6", "subject": "кабель_КЛ1", "attribute": "нд",
                           "value_raw": "ГОСТ 31996-2012", "evidence": ["ev-mm"], "link_level": 2, "link_basis": "позиция"})
        f = s.get("fact", fid(self.c, "mm"))
        self.assertEqual(f["F"], 0)
        k, _ = G.evaluate(s, _prop("discrepancy", [f["id"], fid(self.c, "cab-nd")]))
        self.assertEqual(k, "НЕПРОВЕРЕНО")

    def test_two_places_not_F2(self):
        s = self.c.s
        with s.tx("t", "тест"):
            F.add_evidence(s, {"key": "ev-p1", "doc": "СЕРТ-КАБЕЛЬ", "page": 1, "zone": "шапка", "quote_raw": "ГОСТ 31996-2012",
                               "method": "визуально_модель"})
            F.add_evidence(s, {"key": "ev-p2", "doc": "СЕРТ-КАБЕЛЬ", "page": 1, "zone": "таблица", "quote_raw": "ГОСТ 31996-2012",
                               "method": "ocr"})
            F.add_fact(s, {"key": "two-places", "doc": "СЕРТ-КАБЕЛЬ", "subject": "кабель_КЛ1", "attribute": "нд",
                           "value_raw": "ГОСТ 31996-2012", "evidence": ["ev-p1", "ev-p2"], "link_level": 2,
                           "link_basis": "позиция"})
        self.assertEqual(s.get("fact", fid(self.c, "two-places"))["F"], 1)
        self.assertEqual(s.get("fact", fid(self.c, "cab-nd"))["F"], 2)  # два метода одного места

    def test_claimed_F_cannot_raise(self):
        s = self.c.s
        with s.tx("t", "тест"):
            F.add_fact(s, {"key": "claim", "doc": "ДЕКЛ-ПЕСОК", "subject": "декларация_песок",
                           "attribute": "номер_документа", "value_raw": "ЕАЭС N RU Д-RU.РА02.В.45689/25",
                           "evidence": ["ev-decl-vis"], "F": 3, "link_level": 2, "link_basis": "позиция"})
        self.assertEqual(s.get("fact", fid(self.c, "claim"))["F"], 1)


class T05_Admit(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)

    def tearDown(self):
        self.c.close()

    def iss(self, rule, **kw):
        r = by_rule(self.c, rule, **kw)
        self.assertEqual(len(r), 1, (rule, kw, r))
        return self.c.s.get("issue", r[0]["id"])

    def test_branches(self):
        s = self.c.s
        lse = self.iss("CROSS_RD", lineage="АОСР-4", attribute="марка")
        self.assertEqual(G.admit(s, lse)[0], 1)
        # внутреннее
        self.assertIsNone(G.admit(s, self.iss("CROSS_EST_RD"))[0])
        # приоритет «существенное» без критика
        with s.tx("t", "тест"):
            s.update("issue", lse["id"], {"priority": "существенное"})
        sec, why = G.admit(s, s.get("issue", lse["id"]))
        self.assertIsNone(sec)
        self.assertTrue(any("критиком" in w for w in why))
        FI.review(s, lse["id"], "критик", "НЕ_ОПРОВЕРГНУТО", "РД лист 7 и ИС совпадают, акт отличается")
        self.assertEqual(G.admit(s, s.get("issue", lse["id"]))[0], 1)
        # критическое без решения инженера
        with s.tx("t", "тест"):
            s.update("issue", lse["id"], {"priority": "критическое"})
        self.assertIsNone(G.admit(s, s.get("issue", lse["id"]))[0])
        FI.decide(s, lse["id"], "инженер", "ПОДТВЕРЖДЕНО", "сверено с оригиналом", "28.10.2026")
        self.assertEqual(G.admit(s, s.get("issue", lse["id"]))[0], 1)
        # критик опроверг
        FI.review(s, lse["id"], "критик", "ОПРОВЕРГНУТО", "найдено изменение РД")
        sec, why = G.admit(s, s.get("issue", lse["id"]))
        self.assertIsNone(sec)
        # решение «отклонено» — снято, в 02 нет
        FI.decide(s, lse["id"], "инженер", "ОТКЛОНЕНО", "ошибка извлечения", "28.10.2026")
        self.assertEqual(s.get("issue", lse["id"])["status"], "снято")
        self.assertIsNone(G.admit(s, s.get("issue", lse["id"]))[0])

    def test_fix_value_untraced_and_quote(self):
        s = self.c.s
        gost = self.iss("CROSS_QD", lineage="АОСР-6", attribute="нд")
        self.assertEqual(G.admit(s, gost)[0], 1)
        with s.tx("t", "тест"):
            s.update("issue", gost["id"], {"fix_values_json": json.dumps(["FCT-9999"])})
        sec, why = G.admit(s, s.get("issue", gost["id"]))
        self.assertIsNone(sec)
        self.assertTrue(any("не прослеживается" in w for w in why))
        # цитата без подтверждения: факт с одним визуальным чтением и F, искусственно поднятым в обход ядра,
        # не проходит проверку цитаты
        decl = self.iss("CROSS_QD", lineage="АОСР-3")
        with s.tx("t", "тест"):
            F.add_evidence(s, {"key": "ev-x", "doc": "СЕРТ-КАБЕЛЬ", "page": 1, "zone": "другая", "quote_raw": "ГОСТ 31996-2012",
                               "method": "визуально_модель"})
            F.add_fact(s, {"key": "x1", "doc": "СЕРТ-КАБЕЛЬ", "subject": "кабель_КЛ1", "attribute": "нд",
                           "value_raw": "ГОСТ 31996-2012", "evidence": ["ev-x"], "link_level": 2, "link_basis": "позиция"})
        self.assertFalse(F.fact_quote_ok(s, s.get("fact", fid(self.c, "x1"))))
        self.assertTrue(F.fact_quote_ok(s, s.get("fact", fid(self.c, "decl-no"))))
        self.assertEqual(G.admit(s, decl)[0], 1)

    def test_unverified_layer_quote_blocks_admit(self):
        """Цитата «из текстового слоя» без блока, где её можно найти дословно, не допускается в 02 даже при F2."""
        s = self.c.s
        with s.tx("t", "тест"):
            F.add_subject(s, {"key": "кабель_КЛ2"})
            F.add_evidence(s, {"key": "ev-nolink", "doc": "АОСР-6", "page": 2, "zone": "п6", "quote_raw": "ГОСТ 31995-2013",
                               "method": "текстовый_слой"})
            F.add_fact(s, {"key": "kl2-act", "doc": "АОСР-6", "subject": "кабель_КЛ2", "attribute": "нд",
                           "value_raw": "ГОСТ 31995-2013", "evidence": ["ev-nolink"], "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"],
                           "link_level": 2, "link_basis": "позиция", "field_path": "п6"})
            F.add_fact(s, {"key": "kl2-cert", "doc": "СЕРТ-КАБЕЛЬ", "subject": "кабель_КЛ2", "attribute": "нд",
                           "value_raw": "ГОСТ 31996-2012", "evidence": ["ev-cab-vis", "ev-cab-ocr"], "link_level": 2,
                           "link_basis": "позиция"})
        self.c.cross()
        i = self.c.issues(rule="CROSS_QD", subject="кабель_КЛ2")
        self.assertEqual(len(i), 1)
        # P0.1-FIX2: отметка ВИДИМОСТЬ_ПРОВЕРЕНА на факте больше не даёт F2 (видимость — свойство чтения, т. е.
        # текстового блока); факт без блока — одно чтение F1, поэтому замечание — только вопрос, не раздел 1
        self.assertEqual(s.one("SELECT F FROM fact WHERE key='kl2-act'")["F"], 1)
        self.assertEqual(i[0]["klass"], "ВОПРОС")
        sec, why = G.admit(s, i[0])
        self.assertNotEqual(sec, 1)
        # и прежняя защита сохранена: даже при F2 непроверенная цитата не проходит в раздел 1
        self.assertFalse(F.fact_quote_ok(s, s.get("fact", s.one("SELECT id FROM fact WHERE key='kl2-act'")["id"])))

    def test_provisional_and_question(self):
        s = self.c.s
        q = self.iss("Q_RD_CHANGE")
        self.assertEqual(q["klass"], "ВОПРОС")
        self.assertEqual(G.admit(s, q)[0], 2)
        with s.tx("t", "тест"):
            s.update("issue", q["id"], {"question": ""})
        self.assertIsNone(G.admit(s, s.get("issue", q["id"]))[0])
        with s.tx("t", "тест"):
            s.update("issue", q["id"], {"provisional": 1, "question": "?"})
        self.assertIsNone(G.admit(s, s.get("issue", q["id"]))[0])

    def test_incomplete_approvals_keep_discrepancy(self):
        """Уточнение 2: неполнота согласований не отменяет доказанного различия."""
        s = self.c.s
        tray = self.iss("CROSS_RD", lineage="АОСР-2")
        self.assertEqual(tray["klass"], "РАСХОЖДЕНИЕ")
        self.assertEqual(G.admit(s, tray)[0], 1)
        self.assertIn("согласованию", tray["reasons_json"])
        with s.tx("t", "тест"):
            B.add_basis(s, {"key": "Б3-лист7", "kind": "РД", "B": 3, "quote": "лист 7: лоток арт. 35102",
                            "confirmed_by": "инженер ПТО"})
        FI.submit_agent_proposals(s, [{"rule": "AGENT_TECH_TRAY", "kind": "violation", "docs": ["АОСР-2", "РД-ЛИСТ7"],
                                       "field": "п3",
                                       "subject": "лоток_фасад", "attribute": "артикул", "facts": ["a2-tray", "rd-tray"],
                                       "basis": "Б3-лист7", "conclusion": "C2", "title": "Лоток не по РД"}], "агент")
        v = self.iss("AGENT_TECH_TRAY")
        self.assertEqual(v["klass"], "ВОПРОС")  # без Review уровень C2 не возникает (D05)
        self.assertIn("не принят", v["reasons_json"])
        FI.review(s, v["id"], "критик", "НЕ_ОПРОВЕРГНУТО", "артикул акта отличается от РД")
        v = s.get("issue", v["id"])
        self.assertEqual(v["klass"], "РАСХОЖДЕНИЕ")
        self.assertIn("вывод о нарушении не делается", v["reasons_json"])


class T06_EditorialWithoutBasis(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            c.full()
            q = by_rule(c, "TXT_QUOTES", lineage="АОСР-5")
            self.assertEqual(len(q), 1)
            self.assertIsNone(q[0]["basis_id"])
            self.assertEqual(q[0]["klass"], "РЕДАКЦИОННОЕ")
            self.assertEqual(G.admit(c.s, q[0])[0], 1)
            # то же правило по OCR не запускается для начертания, а при F1 даёт не выше вопроса
            p = _prop("editorial", [], text_blocks=[c.s.one("SELECT id FROM text_block WHERE key='tb-a3-ocr'")["id"]])
            self.assertEqual(G.evaluate(c.s, p)[0], "ВОПРОС")
        finally:
            c.close()


class T07_Conflict(unittest.TestCase):
    def test_cluster_no_winner_and_priority(self):
        c = H.Case()
        try:
            c.full()
            cf = c.s.q("SELECT * FROM conflict WHERE attribute='марка'")
            self.assertEqual(len(cf), 1)
            groups = json.loads(cf[0]["groups_json"])
            srcs = sorted(x["документ"] for g in groups for x in g["источники"])
            self.assertEqual(srcs, ["ИС-1", "АОСР-4", "РД-ЛИСТ7", "СМЕТА"] if False else sorted(["ИС-1", "АОСР-4", "РД-ЛИСТ7", "СМЕТА"]))
            self.assertEqual(len(groups), 2)
            self.assertFalse(any("победитель" in json.dumps(g, ensure_ascii=False) for g in groups))
            # смета (ЛСЭ-300) не примиряет акт: расхождение с РД остаётся
            self.assertEqual(by_rule(c, "CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["klass"], "РАСХОЖДЕНИЕ")
            self.assertEqual(by_rule(c, "CROSS_RD", lineage="ИС-1"), [])
            # изменение РД с B<3 — не становится эталоном; с B3 — становится
            s = c.s
            with s.tx("t", "тест"):
                I.add_document(s, {"lineage_key": "ИЗМ-1", "layer": "изменение_РД"})
                I.link_version(s, "ИЗМ-1", "01_РД/ЭОМ_синт.pdf", 4, 4, "fp:ИЗМ-1")
                H.add_block(s, {"key": "tb-izm", "doc": "ИЗМ-1", "page": 1, "zone": "z", "text_raw": "ЛСЭ300",
                                "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})  # P0.2.1: через зарегистрированные запуски (helpers.add_block)
                F.add_evidence(s, {"key": "ev-izm", "doc": "ИЗМ-1", "page": 1, "zone": "z", "quote_raw": "ЛСЭ300",
                                   "method": "текстовый_слой", "text_block": "tb-izm"})
                B.add_basis(s, {"key": "изм-слабое", "B": 2, "quote": "изменение 1"})
                F.add_fact(s, {"key": "izm-lse", "doc": "ИЗМ-1", "subject": "лента_сигнальная", "attribute": "марка",
                               "value_raw": "ЛСЭ300", "evidence": ["ev-izm"], "link_level": 2, "link_basis": "позиция",
                               "basis": "изм-слабое"})
            c.cross()
            lse = by_rule(c, "CROSS_RD", lineage="АОСР-4", attribute="марка")[0]
            self.assertEqual(lse["status"], "открыто")
            self.assertIn("применимость которого не подтверждена", lse["reasons_json"])
            with s.tx("t", "тест"):
                B.add_basis(s, {"key": "изм-B3", "B": 3, "quote": "изменение 1", "confirmed_by": "инженер ПТО"})
                s.update("fact", fid(c, "izm-lse"), {"basis_id": s.one("SELECT id FROM basis WHERE key='изм-B3'")["id"]})
            c.cross()
            self.assertEqual(c.s.get("issue", lse["id"])["status"], "не_воспроизводится")
        finally:
            c.close()


class T08_Quantities(unittest.TestCase):
    def test_no_cross_layer_sum_and_units(self):
        c = H.Case()
        try:
            c.full()
            sid = c.s.one("SELECT id FROM subject WHERE key='труба_ССД_160'")["id"]
            sk = c.s.q("SELECT * FROM xskip WHERE subject_id=? AND attribute='количество'", (sid,))
            self.assertTrue(any(x["fact_a"] == "a4-ssd-q" and "период" in x["reason"] for x in sk), sk)
            q = by_rule(c, "CROSS_RD_Q", lineage="ИС-1", attribute="количество")
            self.assertEqual(len(q), 1)
            self.assertEqual(q[0]["klass"], "ВОПРОС")
            self.assertIn("разной размерности", q[0]["title"])
            for r in ("CROSS_RD", "CROSS_EST", "CROSS_EST_RD", "CROSS_ID"):
                self.assertEqual(c.issues(rule=r, subject="труба_ССД_160"), [], r)
            # уточнение 1: разные объекты не сравниваются даже при одинаковой характеристике
            self.assertEqual(c.issues(subject="труба_ССД_160", attribute="марка"), [])
        finally:
            c.close()

    def test_free_text_only_question(self):
        """Свободный текст (изготовитель) при различии — только вопрос, не расхождение."""
        c = H.Case()
        try:
            _base(c)
            with c.s.tx("t", "тест"):
                for k, doc, v in (("mk-act", "АОСР-6", "ООО «ЭлПром»"), ("mk-cert", "СЕРТ-КАБЕЛЬ", "ЭлПром Кабель")):
                    F.add_text_block(c.s, {"key": "tb-" + k, "doc": doc, "page": 1, "zone": "изг", "text_raw": v,
                                           "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
                    F.add_evidence(c.s, {"key": "ev-" + k, "doc": doc, "page": 1, "zone": "изг", "quote_raw": v,
                                         "method": "текстовый_слой", "text_block": "tb-" + k})
                    F.add_fact(c.s, {"key": k, "doc": doc, "subject": "кабель_КЛ1", "attribute": "изготовитель",
                                     "value_raw": v, "evidence": ["ev-" + k], "link_level": 2, "link_basis": "позиция",
                                     "field_path": "изг"})
            c.cross()
            i = c.issues(subject="кабель_КЛ1", attribute="изготовитель")
            self.assertEqual([x["rule"] for x in i], ["CROSS_QD_Q"])
            self.assertEqual(i[0]["klass"], "ВОПРОС")
        finally:
            c.close()

    def test_different_subjects_never_compared(self):
        c = H.Case()
        try:
            _base(c)
            with c.s.tx("t", "тест"):
                F.add_subject(c.s, {"key": "другая_лента"})
                F.add_fact(c.s, {"key": "other", "doc": "АОСР-6", "subject": "другая_лента", "attribute": "марка",
                                 "value_raw": "ЛСЭ-150", "evidence": [], "link_level": 2, "link_basis": "позиция"})
            c.cross()
            self.assertEqual(c.issues(subject="другая_лента"), [])
            self.assertEqual(len(by_rule(c, "CROSS_RD", lineage="АОСР-4", attribute="марка")), 1)
        finally:
            c.close()


class T09_TextRules(unittest.TestCase):
    def test_examples(self):
        for rule in R.RULES:
            for t in rule.examples_positive:
                self.assertTrue(R.find(rule, t), f"{rule.code}: не сработало «{t}»")
            for t in rule.examples_negative:
                self.assertFalse(R.find(rule, t), f"{rule.code}: ложное срабатывание «{t}»: {R.find(rule, t)}")
            self.assertTrue(rule.examples_negative, f"{rule.code}: нет отрицательных примеров")

    def test_exceptions_file(self):
        import re, tempfile, os
        rule = next(r for r in R.RULES if r.code == "TXT_NUM_UNIT_SPACE")
        self.assertTrue(R.find(rule, "трансформатор 10кВ-ТМГ"))  # без исключения срабатывает
        d = tempfile.mkdtemp()
        p = os.path.join(d, "exc.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"исключения": {"TXT_NUM_UNIT_SPACE": [r"^\d+кВ-ТМГ$"]}}, f, ensure_ascii=False)
        self.assertFalse(R.find(rule, "трансформатор 10кВ-ТМГ", R.load_exceptions(p)))
        self.assertTrue(R.find(rule, "напряжение 10кВ", R.load_exceptions(p)))

    def test_raw_value_preserved(self):
        """Уточнение 4: дословное значение сохраняется, нормализованное — отдельно."""
        c = H.Case()
        try:
            _base(c)
            f = c.s.get("fact", fid(c, "a4-cert"))
            self.assertEqual(f["value_raw"], "РОСС RU.ТЕСТ.01АА00.00000")
            self.assertIn("З", f["value_raw"])
            self.assertNotEqual(f["value_norm"], f["value_raw"])
            with c.s.tx("t", "тест"):
                F.add_fact(c.s, {"key": "ws", "doc": "АОСР-6", "subject": "кабель_КЛ1", "attribute": "марка",
                                 "value_raw": "ВБбШв  5×240 ", "unit_raw": " мм² "})
            w = c.s.get("fact", fid(c, "ws"))
            self.assertEqual(w["value_raw"], "ВБбШв  5×240 ")
            self.assertEqual(w["unit_raw"], " мм² ")
        finally:
            c.close()


class T10_FixedValueSameId(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            c.full()
            lse = by_rule(c, "CROSS_RD", lineage="АОСР-4", attribute="марка")[0]
            iid = lse["id"]
            hist_before = c.s.q("SELECT * FROM issue_history WHERE issue_id=?", (iid,))
            m = {"documents": [{"lineage_key": "АОСР-4", "versions": [{"file": "03_ИД/Комплект_синт.pdf",
                                                                        "page_from": 8, "page_to": 9,
                                                                        "content_fp": "fp:АОСР-4:v2"}]}],
                 "text_blocks": [{"key": "tb-a4-lse-v2", "doc": "АОСР-4", "page": 1, "zone": "п3",
                                  "text_raw": "п3.материал: ЛСЭ-400", "method": "текстовый_слой",
                                  "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}],
                 "evidence": [{"key": "ev-a4-lse-v2", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-400",
                               "method": "текстовый_слой", "text_block": "tb-a4-lse-v2"}],
                 "facts": [{"key": "a4-lse-v2", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                            "value_raw": "ЛСЭ-400", "evidence": ["ev-a4-lse-v2"], "field_path": "п3.материал",
                            "link_level": 2, "link_basis": "позиция"}]}
            c.load(m)
            c.cross()
            after = c.s.get("issue", iid)
            self.assertEqual(after["status"], "устранено")
            self.assertEqual(c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"], iid)
            h = c.s.q("SELECT * FROM issue_history WHERE issue_id=? ORDER BY id", (iid,))
            self.assertEqual(h[:len(hist_before)], hist_before)
            self.assertIn("новой версии", h[-1]["reason"])
            # ошибка вернулась в версии 3 — тот же ID снова открыт
            m3 = copy.deepcopy(m)
            m3["documents"][0]["versions"][0]["content_fp"] = "fp:АОСР-4:v3"
            for sec in ("text_blocks", "evidence", "facts"):
                for x in m3[sec]:
                    x["key"] = x["key"].replace("v2", "v3")
            m3["text_blocks"][0]["text_raw"] = "п3.материал: ЛСЭ300"
            m3["evidence"][0]["text_block"] = "tb-a4-lse-v3"
            m3["evidence"][0]["quote_raw"] = "ЛСЭ300"
            m3["facts"][0]["evidence"] = ["ev-a4-lse-v3"]
            m3["facts"][0]["value_raw"] = "ЛСЭ300"
            c.load(m3)
            c.cross()
            self.assertEqual(c.s.get("issue", iid)["status"], "открыто")
            self.assertEqual(len(c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")), 1)
        finally:
            c.close()


class T10b_ChangedButStillWrong(unittest.TestCase):
    """Значение исправлено, но всё ещё не совпадает с РД: тот же ID, замечание открыто, без дубля и очереди."""

    def test(self):
        c = H.Case()
        try:
            c.full()
            iid = by_rule(c, "CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]
            n = c.s.one("SELECT COUNT(*) n FROM issue")["n"]
            m = {"documents": [{"lineage_key": "АОСР-4", "versions": [{"file": "03_ИД/Комплект_синт.pdf",
                                                                        "page_from": 8, "page_to": 9,
                                                                        "content_fp": "fp:АОСР-4:v2"}]}],
                 "text_blocks": [{"key": "tb-350", "doc": "АОСР-4", "page": 1, "zone": "п3",
                                  "text_raw": "п3.материал: ЛСЭ-350", "method": "текстовый_слой",
                                  "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}],
                 "evidence": [{"key": "ev-350", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-350",
                               "method": "текстовый_слой", "text_block": "tb-350"}],
                 "facts": [{"key": "a4-lse-350", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                            "value_raw": "ЛСЭ-350", "evidence": ["ev-350"], "field_path": "п3.материал",
                            "link_level": 2, "link_basis": "позиция"}]}
            c.load(m)
            st = c.cross()
            self.assertEqual(st["в_очередь"], 0)
            i = c.s.get("issue", iid)
            self.assertEqual(i["status"], "открыто")
            self.assertIn("ЛСЭ-350", i["title"])
            self.assertEqual(len(c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")), 1)
            # новое замечание допустимо только одно — CROSS_EST: ЛСЭ-350 теперь отличается и от сметы (ЛСЭ-300)
            new = c.s.q("SELECT rule FROM issue ORDER BY id")[n:]
            self.assertEqual([r["rule"] for r in new], ["CROSS_EST"])
            self.assertEqual(c.s.one("SELECT COUNT(*) n FROM observation WHERE issue_id=?", (iid,))["n"], 2)
        finally:
            c.close()


class T10c_NewVersionNotChecked(unittest.TestCase):
    """Новая версия получена, но поле замечания в ней не проверено — замечание НЕ считается устранённым."""

    def test(self):
        c = H.Case()
        try:
            c.full()
            open_a4 = [i["id"] for i in c.issues(lineage="АОСР-4") if i["status"] == "открыто"]
            self.assertTrue(open_a4)
            c.load({"documents": [{"lineage_key": "АОСР-4", "versions": [{"file": "03_ИД/Комплект_синт.pdf", "page_from": 8,
                                                                           "page_to": 9, "content_fp": "fp:АОСР-4:v2"}]}]})
            st1, st2 = c.cross(), c.rules()
            self.assertEqual(st1["устранено"] + st2["устранено"], 0)
            for iid in open_a4:
                self.assertEqual(c.s.get("issue", iid)["status"], "открыто", iid)
                h = c.s.q("SELECT * FROM issue_history WHERE issue_id=? AND field='проверка_новой_версии'", (iid,))
                self.assertEqual(len(h), 1)
            c.cross()  # повторный прогон не плодит записи истории
            self.assertEqual(len(c.s.q("SELECT * FROM issue_history WHERE issue_id=? AND field='проверка_новой_версии'",
                                       (open_a4[0],))), 1)
        finally:
            c.close()


class T11_PageReorder(unittest.TestCase):
    def test_same_ids(self):
        c = H.Case()
        try:
            d1 = c.full()
            rel = "03_ИД/Комплект_синт.pdf"
            (c.obj / rel).write_bytes(b"%PDF-1.4 synthetic combined ID, pages reordered\n")
            c.intake()
            m = {"documents": [{"lineage_key": lin, "versions": [{"file": rel, "page_from": 30 - pt, "page_to": 30 - pf,
                                                                  "content_fp": f"fp:{lin}:v1"}]}
                               for lin, _, _, f, pf, pt in CC.UNITS if f == rel]}
            dvs_before = c.s.one("SELECT COUNT(*) n FROM docversion")["n"]
            c.load(m)
            self.assertEqual(c.s.one("SELECT COUNT(*) n FROM docversion")["n"], dvs_before)
            run_cross = c.cross()
            run_rules = c.rules()
            for st in (run_cross, run_rules):
                self.assertEqual((st["новых"], st["в_очередь"], st["устранено"], st["не_воспроизводится"]), (0, 0, 0, 0), st)
            d2 = c.export()
            st = S.id_stability(d1, d2)
            self.assertTrue(st["стабильно"], st)
            self.assertEqual({i["ID"]: i["статус"] for i in d1["замечания"]},
                             {i["ID"]: i["статус"] for i in d2["замечания"]})
            self.assertEqual(c.s.one("SELECT COUNT(*) n FROM docloc WHERE page_from=30-9")["n"], 1)
        finally:
            c.close()


class T12_NewSourceOnlyDependents(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            d1 = c.full()
            s = c.s
            with s.tx("t", "тест"):
                I.add_document(s, {"lineage_key": "ИЗМ-2", "layer": "изменение_РД"})
                I.link_version(s, "ИЗМ-2", "01_РД/ЭОМ_синт.pdf", 5, 5, "fp:ИЗМ-2")
                F.add_text_block(s, {"key": "tb-izm2", "doc": "ИЗМ-2", "page": 1, "zone": "z", "text_raw": "ЛСЭ300",
                                     "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
                F.add_evidence(s, {"key": "ev-izm2", "doc": "ИЗМ-2", "page": 1, "zone": "z", "quote_raw": "ЛСЭ300",
                                   "method": "текстовый_слой", "text_block": "tb-izm2"})
                B.add_basis(s, {"key": "изм2", "B": 3, "quote": "изм. 2 лист 7", "confirmed_by": "инженер ПТО"})
                F.add_fact(s, {"key": "izm2", "doc": "ИЗМ-2", "subject": "лента_сигнальная", "attribute": "марка",
                               "value_raw": "ЛСЭ300", "evidence": ["ev-izm2"], "link_level": 2, "link_basis": "позиция",
                               "basis": "изм2"})
            c.cross()
            d2 = c.export()
            b = {i["ID"]: (i["статус"], i["класс"]) for i in d1["замечания"]}
            a = {i["ID"]: (i["статус"], i["класс"]) for i in d2["замечания"]}
            changed = {k for k in b if b[k] != a.get(k)}
            dep = {i["ID"] for i in d1["замечания"] if i["якорь"]["subject"] == "лента_сигнальная"}
            self.assertTrue(changed, "изменение РД должно повлиять на зависимые замечания")
            self.assertTrue(changed <= dep, f"изменились независимые замечания: {changed - dep}")
            self.assertTrue(set(b) <= set(a))
        finally:
            c.close()


class T13_Ambiguity(unittest.TestCase):
    def test_queue_and_relink(self):
        c = H.Case()
        try:
            c.full()
            old = by_rule(c, "CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]
            m = {"documents": [{"lineage_key": "АОСР-4", "versions": [{"file": "03_ИД/Комплект_синт.pdf", "page_from": 8,
                                                                        "page_to": 9, "content_fp": "fp:АОСР-4:v2"}]}],
                 "text_blocks": [{"key": "tb-v2", "doc": "АОСР-4", "page": 1, "zone": "п4", "text_raw": "п4.материал: ЛСЭ300",
                                  "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}],
                 "evidence": [{"key": "ev-v2", "doc": "АОСР-4", "page": 1, "zone": "п4", "quote_raw": "ЛСЭ300",
                               "method": "текстовый_слой", "text_block": "tb-v2"}],
                 "facts": [{"key": "a4-lse-v2", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                            "value_raw": "ЛСЭ300", "evidence": ["ev-v2"], "field_path": "п4.материал", "link_level": 2,
                            "link_basis": "позиция"}]}
            c.load(m)
            c.cross()
            q = FI.queue(c.s)
            self.assertEqual(len(q), 1)
            prov = c.s.get("issue", q[0]["provisional_issue"])
            self.assertTrue(prov["id"].startswith("PTO-TEST-Q-"))
            self.assertIn(old, json.loads(q[0]["candidates_json"]))
            self.assertIsNone(G.admit(c.s, prov)[0])
            res = FI.resolve_queue(c.s, q[0]["id"], "relink", "инженер", "то же замечание, пункт перенумерован", old)
            self.assertEqual(res, old)
            self.assertEqual(FI.resolve_id(c.s, prov["id"])["id"], old)
            self.assertEqual(c.s.get("issue", old)["status"], "открыто")
            n_before = c.s.one("SELECT COUNT(*) n FROM issue")["n"]
            st = c.cross()
            self.assertEqual(st["в_очередь"], 0)
            self.assertEqual(c.s.one("SELECT COUNT(*) n FROM issue")["n"], n_before)
            self.assertEqual(G.admit(c.s, c.s.get("issue", old))[0], 1)
        finally:
            c.close()


class T14_MergeSplit(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            c.full()
            ev_before = c.s.one("SELECT COUNT(*) n FROM event")["n"]
            pvc = sorted(i["id"] for i in c.issues(rule="CROSS_QD", attribute="материал"))
            self.assertEqual(len(pvc), 3)
            keep = FI.merge(c.s, pvc[0], pvc[1], "инженер", "одна ошибка в серии")
            self.assertEqual(keep, pvc[0])
            self.assertEqual(FI.resolve_id(c.s, pvc[1])["id"], pvc[0])
            self.assertEqual(c.s.get("issue", pvc[1])["status"], "объединено")
            # повторная проверка не создаёт дубля и не «размораживает» объединённое
            st = c.cross()
            self.assertEqual(st["новых"], 0)
            self.assertEqual(c.s.get("issue", pvc[1])["status"], "объединено")
            obs = c.s.q("SELECT * FROM observation WHERE issue_id=? ORDER BY id", (pvc[0],))
            other = [o["id"] for o in obs if json.loads(o["snapshot_json"])["anchor"]["lineages"] == ["АОСР-5"]]
            self.assertTrue(other)
            new = FI.split(c.s, pvc[0], other, "инженер", "разные документы")
            maxnum = max(int(i["id"].split("-")[-1]) for i in c.s.q("SELECT id FROM issue WHERE provisional=0"))
            self.assertEqual(int(new.split("-")[-1]), maxnum)
            self.assertNotIn(new, pvc)  # номер не переиспользован
            with self.assertRaises(PtoError):
                FI.split(c.s, pvc[0], [o["id"] for o in c.s.q("SELECT id FROM observation WHERE issue_id=?", (pvc[0],))
                                       ][:1], "инженер", "дубль")
            self.assertGreater(c.s.one("SELECT COUNT(*) n FROM event")["n"], ev_before)
            self.assertTrue(c.s.verify_log()["целостность_подтверждена"])
        finally:
            c.close()


class T15_Idempotent(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            d1 = c.full()
            for _ in range(2):
                a, b = c.cross(), c.rules()
                for st in (a, b):
                    self.assertEqual((st["новых"], st["в_очередь"], st["повторно_открыто"], st["устранено"],
                                      st["не_воспроизводится"]), (0, 0, 0, 0, 0), st)
            d2 = c.export()
            self.assertEqual([i["ID"] for i in d1["замечания"]], [i["ID"] for i in d2["замечания"]])
            self.assertEqual(S.id_stability(d1, d2)["дубли"], 0)
        finally:
            c.close()


class T16_Coverage(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            c.full()
            rej = c.s.q("SELECT * FROM rejected")
            self.assertEqual(len(rej), 1)
            self.assertIn("доп_сведения", rej[0]["anchor_json"])
            self.assertEqual(c.issues(rule="AGENT_NORM_ABSENCE"), [])
            dv = I.current_dv(c.s, "АОСР-6")
            with c.s.tx("t", "тест"):
                COV.set_zone(c.s, {"doc": "АОСР-6", "page": 1, "zone": "шапка", "status": None, "method": "текстовый_слой"})
            st, why = COV.page_status(c.s, dv, 1)
            self.assertEqual(st, "НЕ_ПРОВЕРЕНА")
            self.assertEqual(COV.page_status(c.s, dv, 2)[0], "НЕ_ПРОВЕРЕНА")  # зон нет вовсе
            # полное покрытие: отсутствие допускается к оценке (не отклоняется), но без B3 — только вопрос
            with c.s.tx("t", "тест"):
                COV.set_zone(c.s, {"doc": "АОСР-6", "page": 1, "zone": "шапка", "status": "F2"})
                COV.set_zone(c.s, {"doc": "АОСР-6", "page": 1, "zone": "п8", "status": "F2"})
                COV.set_field(c.s, {"doc": "АОСР-6", "field": "доп_сведения", "page": 1, "zone": "п8",
                                    "status": "НЕ_НАЙДЕНО_ПОСЛЕ_ПОЛНОГО_ПРОСМОТРА"})
            self.assertEqual(COV.page_status(c.s, dv, 1)[0], "ПРОВЕРЕНА")
            self.assertTrue(COV.absence_allowed(c.s, dv, "доп_сведения")[0])
            FI.submit_agent_proposals(c.s, [{"rule": "AGENT_NORM_ABSENCE", "kind": "absence", "docs": ["АОСР-6"],
                                             "field": "доп_сведения", "title": "нет строки", "conclusion": "C1"}], "агент")
            a = c.issues(rule="AGENT_NORM_ABSENCE", lineage="АОСР-6")
            self.assertEqual(len(a), 1)
            self.assertEqual(a[0]["klass"], "ВОПРОС")
        finally:
            c.close()


class T17_Editions(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            with c.s.tx("t", "тест"):
                B.add_basis(c.s, {"key": "СИНТ-НОРМА", "kind": "норматив", "B": 2, "quote": "синтетический текст",
                                  "editions": [{"label": "ред. 1", "valid_from": "01.09.2023", "valid_to": "28.02.2026",
                                                "B": 2, "quote": "ред. 1"},
                                               {"label": "ред. 2", "valid_from": "01.03.2026", "B": 2, "quote": "ред. 2"}]})
            e, st, _ = B.select_edition(c.s, "СИНТ-НОРМА", ["15.02.2026"])
            self.assertEqual((e["label"], st), ("ред. 1", "ОДНОЗНАЧНО"))
            e, st, _ = B.select_edition(c.s, "СИНТ-НОРМА", ["10.03.2026", "2026-03-20"])
            self.assertEqual((e["label"], st), ("ред. 2", "ОДНОЗНАЧНО"))
            e, st, why = B.select_edition(c.s, "СИНТ-НОРМА", ["20.02.2026", "05.03.2026"])
            self.assertIsNone(e)
            self.assertEqual(st, "ВОПРОС_РЕДАКЦИЯ_НЕОДНОЗНАЧНА")
            e, st, _ = B.select_edition(c.s, "СИНТ-НОРМА", ["01.01.2020"])
            self.assertEqual(st, "ВОПРОС_РЕДАКЦИЯ_НЕ_УСТАНОВЛЕНА")
            # уровень B понижается без цитаты и без подтверждения применимости
            with c.s.tx("t", "тест"):
                B.add_basis(c.s, {"key": "без-цитаты", "B": 3})
                B.add_basis(c.s, {"key": "без-подтв", "B": 3, "quote": "текст"})
            self.assertEqual(c.s.one("SELECT B FROM basis WHERE key='без-цитаты'")["B"], 1)
            self.assertEqual(c.s.one("SELECT B FROM basis WHERE key='без-подтв'")["B"], 2)
        finally:
            c.close()


def _iss(id_, sec, klass="РАСХОЖДЕНИЕ", status="открыто", **anchor):
    a = {"rule": "R", "lineages": [], "field": "", "subject": "", "attribute": "", "ctx": ""}
    a.update(anchor)
    return {"ID": id_, "раздел_02": sec, "класс": klass, "статус": status, "временный": False, "якорь": a,
            "якорь_ключ": json.dumps(a, sort_keys=True), "причины_недопуска": [], "причины_класса": []}


class T18_Scoring(unittest.TestCase):
    def test_hand_calculated(self):
        exp = {"замечания": [
            _iss("A", 1, rule="R1", lineages=["Д1"]),           # TP (G1)
            _iss("B", 1, rule="R2", lineages=["Д2"]),           # FP (G3 ЛОЖНОЕ)
            _iss("C", 2, "ВОПРОС", rule="R3", lineages=["Д3"]),  # G2 ИСТИННАЯ найдено как вопрос → FN
            _iss("D", 1, rule="R4", lineages=["Д4"]),           # пересерьёзность (G4 ВОПРОС)
            _iss("E", 1, rule="R5", lineages=["Д5"]),           # неразмечено
            _iss("F", None, rule="R6", lineages=["Д6"]),        # ловушка G5 пройдена (не в р1)
            _iss("G", 1, rule="R7", lineages=["Д7"], status="устранено"),  # неактивно — не считается
        ]}
        gold = {"items": [
            {"id": "G1", "match": {"rule": "R1"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G2", "match": {"rule": "R3"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РЕДАКЦИОННОЕ"},
            {"id": "G3", "match": {"rule": "R2"}, "label": "ЛОЖНОЕ"},
            {"id": "G4", "match": {"rule": "R4"}, "label": "ВОПРОС"},
            {"id": "G5", "match": {"rule": "R6"}, "label": "ЛОЖНОЕ"},
            {"id": "G6", "match": {"rule": "R7"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G7", "match": {"rule": "R9"}, "label": "СПОРНО_ВНЕ_ЭТАЛОНА"},
        ]}
        r = S.score(exp, gold)
        sv = r["сводка"]
        self.assertEqual((sv["выдано_в_02_р1"], sv["TP"], sv["FN"], sv["FP"], sv["пересерьёзность"], sv["ложные_в_02"]),
                         (4, 1, 2, 1, 1, 2))
        self.assertEqual(sv["точность"], round(1 / 3, 4))
        self.assertEqual(sv["полнота"], round(1 / 3, 4))
        self.assertEqual(sv["ловушки_доля"], 0.5)
        self.assertEqual(r["неразмечено_в_02_р1"], ["E"])
        self.assertEqual({x["эталон"]: x["как"] for x in r["FN"]}, {"G2": "найдено как вопрос", "G6": "не найдено"})
        self.assertEqual(sv["полнота_по_классам"], {"РАСХОЖДЕНИЕ": 0.5, "РЕДАКЦИОННОЕ": 0.0})
        with self.assertRaises(ValueError):
            S.score(exp, {"items": [{"id": "x", "match": {}, "label": "НЕВЕРНАЯ"}]})

    def test_control_pipeline(self):
        c = H.Case()
        try:
            r1 = S.score(c.full(), CC.GOLD)["сводка"]
            # до второго чтения декларации РА01/РА02 — найдено только как вопрос
            self.assertEqual(r1["FP"] + r1["пересерьёзность"], 0)
            self.assertEqual(r1["TP"], 9)
            c.load(CC.SECOND_READING)
            c.cross()
            res = S.score(c.export(), CC.GOLD)
            sv = res["сводка"]
            self.assertEqual((sv["TP"], sv["FN"], sv["FP"], sv["пересерьёзность"]), (10, 1, 0, 0), res)
            self.assertEqual(sv["ловушки_доля"], 1.0)
            self.assertEqual(sv["неразмечено_в_02_р1"], 0, res["неразмечено_в_02_р1"])
            self.assertEqual([x["эталон"] for x in res["FN"]], ["G20-Проклака"])  # орфография по словарю — P1
            self.assertEqual(res["FN"][0]["как"], "не найдено")
        finally:
            c.close()


class T19_Repeatability(unittest.TestCase):
    def test(self):
        exports = []
        for _ in range(3):
            c = H.Case()
            try:
                exports.append(c.full(second_reading=True))
            finally:
                c.close()
        r = S.repeatability(exports)
        self.assertEqual(r["jaccard_средний"], 1.0)
        self.assertEqual(r["смена_класса_или_раздела"], 0)
        self.assertTrue(S.id_stability(exports[0], exports[2])["стабильно"])
        # метрика повторяемости чувствительна: удаление одного замечания снижает Jaccard
        e2 = copy.deepcopy(exports[1])
        e2["замечания"] = [i for i in e2["замечания"] if i["раздел_02"] != 1][:0] + \
            [i for i in e2["замечания"] if i["раздел_02"] == 1][1:]
        self.assertLess(S.repeatability([exports[0], e2])["jaccard_средний"], 1.0)


class T20_LogIntegrity(unittest.TestCase):
    def _raw(self, c):
        con = sqlite3.connect(str(c.case / "pto.db"))
        return con

    def test_detected_and_not_detected(self):
        c = H.Case()
        try:
            c.full()
            self.assertTrue(c.s.verify_log()["целостность_подтверждена"])
            c.s.close()
            con = self._raw(c)
            iid = con.execute("SELECT id FROM issue LIMIT 1").fetchone()[0]
            con.execute("UPDATE issue SET klass='НАРУШЕНИЕ' WHERE id=?", (iid,))
            con.commit()
            c.s = H.Store.open(c.case)
            r = c.s.verify_log()
            self.assertFalse(r["состояние_совпадает_с_журналом"], r)
            c.s.close()
            con.execute("UPDATE issue SET klass=(SELECT klass FROM issue WHERE id=?) WHERE id=?", (iid, iid))
            # подмена содержимого события
            seq, payload = con.execute("SELECT seq, payload FROM event WHERE seq=3").fetchone()
            con.execute("UPDATE event SET payload=? WHERE seq=3", (payload.replace("АОСР", "АОCР", 1),))
            con.commit()
            c.s = H.Store.open(c.case)
            self.assertFalse(c.s.verify_log()["цепочка_цела"])
            c.s.close()
        finally:
            c.close()

    def test_truncation_and_consistent_rewrite(self):
        c = H.Case()
        try:
            c.full()
            c.s.close()
            con = self._raw(c)
            last = con.execute("SELECT MAX(seq) FROM event").fetchone()[0]
            con.execute("DELETE FROM event WHERE seq=?", (last,))
            con.commit()
            c.s = H.Store.open(c.case)
            r = c.s.verify_log()
            self.assertFalse(r["якоря_совпадают"], r)
            self.assertFalse(r["целостность_подтверждена"])
            c.s.close()
            # честная граница гарантий: согласованная перезапись базы и anchors.log НЕ обнаруживается
            c2 = H.Case()
            try:
                c2.full()
                c2.s.close()
                import shutil
                shutil.copy(c2.case / "pto.db", c.case / "pto.db")
                shutil.copy(c2.case / "anchors.log", c.case / "anchors.log")
                c.s = H.Store.open(c.case)
                self.assertTrue(c.s.verify_log()["целостность_подтверждена"])
                self.assertIn("не обнаруживается", c.s.verify_log()["гарантии"])
            finally:
                c2.close()
        finally:
            c.close()


class T21_Export(unittest.TestCase):
    def test(self):
        c = H.Case()
        try:
            c.full(second_reading=True)
            with c.s.tx("t", "тест"):
                iid = c.s.q("SELECT id FROM issue LIMIT 1")[0]["id"]
                c.s.update("issue", iid, {"title": "=HYPERLINK(\"x\")"})
            out, data = H.E.export(c.s, c.out)
            ids_db = [r["id"] for r in c.s.q("SELECT id FROM issue ORDER BY provisional, id")]
            js = json.loads((out / "04_Свод_замечаний.json").read_text(encoding="utf-8"))
            self.assertEqual([i["ID"] for i in js["замечания"]], ids_db)
            import csv
            rows = list(csv.DictReader((out / "04_Свод_замечаний.csv").read_text(encoding="utf-8-sig").splitlines(),
                                       delimiter=";"))
            self.assertEqual([r["ID"] for r in rows], ids_db)
            bad = [r for r in rows if r["ID"] == iid][0]
            self.assertTrue(bad["заголовок"].startswith("'="))
            raw = [f for i in js["замечания"] for f in i["факты"] if f["факт"] == "a4-cert"]
            self.assertEqual(raw[0]["значение_дословно"], "РОСС RU.ТЕСТ.01АА00.00000")
            self.assertTrue(js["неизменность_исходников"]["исходники_не_изменены"])
            self.assertIn("не выполнялась", js["внимание"])
        finally:
            c.close()


class T22_ControlCases(unittest.TestCase):
    """Восемь контрольных случаев ТЗ на синтетическом комплекте."""

    def setUp(self):
        self.c = H.Case()
        self.c.full()

    def tearDown(self):
        self.c.close()

    def one(self, **kw):
        r = self.c.issues(**kw)
        self.assertEqual(len(r), 1, (kw, [x["id"] for x in r]))
        return r[0]

    def test_1_ra01_ra02_question_then_discrepancy_same_id(self):
        i = self.one(rule="CROSS_QD", lineage="АОСР-3")
        self.assertEqual(i["klass"], "ВОПРОС")
        self.assertEqual(G.admit(self.c.s, i)[0], 2)
        self.c.load(CC.SECOND_READING)
        self.c.cross()
        j = self.one(rule="CROSS_QD", lineage="АОСР-3")
        self.assertEqual(j["id"], i["id"])
        self.assertEqual(j["klass"], "РАСХОЖДЕНИЕ")
        self.assertIn("РА01", j["title"])
        self.assertIn("РА02", j["title"])

    def test_2_lse(self):
        self.assertEqual(self.one(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")["klass"], "РАСХОЖДЕНИЕ")
        self.assertEqual(self.one(rule="CROSS_EST_RD", attribute="марка")["audience"], "внутреннее")
        self.assertEqual(self.c.issues(rule="CROSS_RD", lineage="ИС-1"), [])
        self.assertEqual(self.c.issues(rule="CROSS_EST", lineage="АОСР-4", attribute="марка"), [])

    def test_3_pvc_series(self):
        pvc = self.c.issues(rule="CROSS_QD", attribute="материал")
        self.assertEqual(sorted((json.loads(i["anchor_json"])["lineages"][0], json.loads(i["anchor_json"])["field"])
                                for i in pvc), [("АОСР-4", "п7"), ("АОСР-5", "п1"), ("АОСР-6", "п1")])
        self.assertEqual(len({i["series_key"] for i in pvc}), 1)
        self.assertEqual(self.c.issues(lineage="АОСР-5", field="п3"), [])

    def test_4_43pcs_160m(self):
        self.assertEqual(self.one(lineage="ИС-1", attribute="количество")["klass"], "ВОПРОС")
        self.assertEqual(self.c.issues(attribute="диаметр"), [])

    def test_5_absence_rejected(self):
        self.assertEqual(self.c.issues(rule="AGENT_NORM_ABSENCE"), [])
        self.assertEqual(len(self.c.s.q("SELECT * FROM rejected")), 1)

    def test_6_sequence_not_violation(self):
        i = self.one(rule="AGENT_TECH_SEQUENCE")
        self.assertEqual(i["klass"], "ВОПРОС")
        self.assertEqual(G.admit(self.c.s, i)[0], 2)

    def test_7_standards(self):
        self.assertEqual(self.one(rule="CROSS_QD", lineage="АОСР-6", attribute="нд")["klass"], "РАСХОЖДЕНИЕ")
        self.assertEqual(self.one(rule="AGENT_NORM_STD")["klass"], "ВОПРОС")
        from pto_core.normalize import parse_standard
        self.assertEqual(parse_standard("ГОСТ Р МЭК 61386.1-2014")["kind"], "ГОСТ Р МЭК")
        self.assertEqual(parse_standard("ГОСТ 31996-2012 «Кабели силовые…»")["year"], "2012")
        self.assertEqual(parse_standard("СП 48.13330.2019")["year"], "2019")

    def test_8_letter_rd_smeta_id(self):
        self.assertEqual(self.one(rule="CROSS_RD", lineage="АОСР-2")["klass"], "РАСХОЖДЕНИЕ")
        q = self.one(rule="Q_RD_CHANGE", lineage="АОСР-2")
        self.assertEqual(G.admit(self.c.s, q)[0], 2)

    def test_traps_editorial(self):
        self.assertEqual(self.c.issues(lineage="АОСР-6", field="п1.текст"), [])
        self.assertEqual(self.c.issues(lineage="АОСР-3", field="подписи.текст"), [])
        self.assertEqual(len(self.c.issues(rule="RAW_SPELLING", lineage="АОСР-4")), 1)


if __name__ == "__main__":
    unittest.main()
