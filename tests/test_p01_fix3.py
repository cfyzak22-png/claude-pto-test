"""Регрессионные тесты P0.1-FIX3: положительные и отрицательные сценарии к A01 и A02
(tests/test_independent_fix3.py — файл аудитора без изменений). Все данные синтетические."""
import copy, json, unittest
import helpers as H
from helpers import CC
from pto_core import findings as FI, gates as G, facts as F, intake as I, scoring as S, basis as B


def new_version(c, doc, fp, pf, pt, items):
    """Новая версия документа с фактами/текстом: items — [(key, field, zone, value, subject, attribute)]."""
    m = {"documents": [{"lineage_key": doc, "versions": [{"file": "03_ИД/Комплект_синт.pdf", "page_from": pf,
                                                         "page_to": pt, "content_fp": fp}]}],
         "text_blocks": [], "evidence": [], "facts": []}
    for key, field, zone, value, subj, attr in items:
        m["text_blocks"].append({"key": "tb-" + key, "doc": doc, "page": 1, "zone": zone, "field_path": field,
                                 "text_raw": value, "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
        if subj:
            m["evidence"].append({"key": "ev-" + key, "doc": doc, "page": 1, "zone": zone, "quote_raw": value,
                                  "method": "текстовый_слой", "text_block": "tb-" + key})
            m["facts"].append({"key": key, "doc": doc, "subject": subj, "attribute": attr, "value_raw": value,
                               "evidence": ["ev-" + key], "field_path": field, "link_level": 2, "link_basis": "позиция"})
    c.load(m)


def silent_run(c, rule, lineages):
    """Детектор «пропустил» замечание: прогон с объявленной полной областью и без предложений."""
    with c.s.tx("t", "тест"):
        rid = I.new_run(c.s, "crosscheck", "тест", {}, {})
    return FI.process(c.s, rid, [], {"rules": [rule], "lineages": lineages}, "тест")


class A01_ResolutionProof(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)
        self.lse = self.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]

    def tearDown(self):
        self.c.close()

    def status(self, iid):
        return self.c.s.get("issue", iid)["status"]

    def test_wrong_value_kept_open_and_still_admitted(self):
        new_version(self.c, "АОСР-4", "v2", 8, 9, [("bad", "п3.материал", "п3", "ЛСЭ300", "лента_сигнальная", "марка")])
        silent_run(self.c, "CROSS_RD", ["АОСР-4"])
        self.assertEqual(self.status(self.lse), "открыто")
        h = self.c.s.q("SELECT * FROM issue_history WHERE issue_id=? AND new='СОХРАНЯЕТСЯ'", (self.lse,))
        self.assertEqual(len(h), 1)
        self.assertIn("подтверждает", h[0]["reason"])
        self.assertEqual(G.admit(self.c.s, self.c.s.get("issue", self.lse))[0], 1)

    def test_proven_fix_closes_even_without_detector(self):
        new_version(self.c, "АОСР-4", "v2", 8, 9, [("good", "п3.материал", "п3", "ЛСЭ-400", "лента_сигнальная", "марка")])
        silent_run(self.c, "CROSS_RD", ["АОСР-4"])
        self.assertEqual(self.status(self.lse), "устранено")
        h = self.c.s.q("SELECT reason FROM issue_history WHERE issue_id=? AND new='устранено'", (self.lse,))
        self.assertIn("совпадает с эталоном", h[-1]["reason"])

    def test_contradictory_reference_needs_recheck_not_closure(self):
        with self.c.s.tx("t", "тест"):
            F.add_text_block(self.c.s, {"key": "tb-rd2", "doc": "РД-СПЕЦ", "page": 1, "zone": "z", "text_raw": "ЛСЭ-300",
                                        "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
            F.add_evidence(self.c.s, {"key": "ev-rd2", "doc": "РД-СПЕЦ", "page": 1, "zone": "z", "quote_raw": "ЛСЭ-300",
                                      "method": "текстовый_слой", "text_block": "tb-rd2"})
            F.add_fact(self.c.s, {"key": "rd2", "doc": "РД-СПЕЦ", "subject": "лента_сигнальная", "attribute": "марка",
                                  "value_raw": "ЛСЭ-300", "evidence": ["ev-rd2"], "link_level": 2, "link_basis": "позиция"})
        self.c.cross()
        self.assertEqual(self.status(self.lse), "требует_повторной_проверки")
        self.assertIsNone(G.admit(self.c.s, self.c.s.get("issue", self.lse))[0])

    def test_unreliable_reference_not_proof(self):
        with self.c.s.tx("t", "тест"):
            F.add_subject(self.c.s, {"key": "лента_3"})
            for k, doc, v, m in (("r3", "РД-ЛИСТ7", "ЛСЭ-400", "текстовый_слой"), ("a3", "АОСР-4", "ЛСЭ-300", "текстовый_слой")):
                F.add_text_block(self.c.s, {"key": "tb-" + k, "doc": doc, "page": 1, "zone": "q", "text_raw": v,
                                            "method": m, "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
                F.add_evidence(self.c.s, {"key": "ev-" + k, "doc": doc, "page": 1, "zone": "q", "quote_raw": v, "method": m,
                                          "text_block": "tb-" + k})
                F.add_fact(self.c.s, {"key": k, "doc": doc, "subject": "лента_3", "attribute": "марка", "value_raw": v,
                                      "evidence": ["ev-" + k], "field_path": "q", "link_level": 2, "link_basis": "позиция"})
        self.c.cross()
        iid = self.c.issues(rule="CROSS_RD", subject="лента_3")[0]["id"]
        # эталон стал ненадёжным (LAYER_MISMATCH), значение акта «исправлено» — ядро не может доказать устранение
        with self.c.s.tx("t", "тест"):
            F.attach_evidence(self.c.s, "r3", [], flags_add=["LAYER_MISMATCH"])
        new_version(self.c, "АОСР-4", "v2", 8, 9, [("a3b", "q", "q", "ЛСЭ-400", "лента_3", "марка")])
        self.c.cross()
        self.assertNotEqual(self.status(iid), "устранено")

    def test_text_rule_fixed_kept_and_moved(self):
        q = self.c.issues(rule="TXT_QUOTES", lineage="АОСР-5")[0]["id"]
        # та же ошибка в том же месте, детектор «пропустил» — открыто
        new_version(self.c, "АОСР-5", "v2", 11, 12,
                    [("t1", "п1.текст", "п1", "«Прокладка гофрированных ПВХ труб» » для прокладки кабеля", None, None)])
        silent_run(self.c, "TXT_QUOTES", ["АОСР-5"])
        self.assertEqual(self.status(q), "открыто")
        # ошибка в другом месте поля — требует повторной проверки (сопоставление), не «устранено»
        new_version(self.c, "АОСР-5", "v3", 11, 12,
                    [("t2", "п1.текст", "п1", "Прокладка «гофрированных ПВХ труб для прокладки кабеля", None, None)])
        silent_run(self.c, "TXT_QUOTES", ["АОСР-5"])
        self.assertEqual(self.status(q), "требует_повторной_проверки")
        # исправлено — устранено
        new_version(self.c, "АОСР-5", "v4", 11, 12,
                    [("t3", "п1.текст", "п1", "«Прокладка гофрированных ПНД труб» для прокладки кабеля", None, None)])
        silent_run(self.c, "TXT_QUOTES", ["АОСР-5"])
        self.assertEqual(self.status(q), "устранено")

    def test_agent_issue_never_auto_closed(self):
        FI.submit_agent_proposals(self.c.s, [{"rule": "AGENT_X", "kind": "discrepancy", "docs": ["АОСР-4", "РД-ЛИСТ7"],
                                              "field": "п3.материал", "subject": "лента_сигнальная", "attribute": "марка",
                                              "facts": ["a4-lse", "rd-lse"], "title": "марка"}], "агент")
        iid = self.c.s.one("SELECT id FROM issue WHERE rule='AGENT_X'")["id"]
        silent_run(self.c, "AGENT_X", ["АОСР-4", "РД-ЛИСТ7"])
        self.assertNotIn(self.status(iid), ("устранено", "не_воспроизводится"))

    def test_recheck_status_reopened_by_new_observation_same_id(self):
        self.test_contradictory_reference_needs_recheck_not_closure()
        with self.c.s.tx("t", "тест"):
            self.c.s.update("fact", self.c.s.one("SELECT id FROM fact WHERE key='rd2'")["id"], {"status": "заменён"})
        self.c.cross()
        self.assertEqual(self.status(self.lse), "открыто")
        self.assertEqual(len(self.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")), 1)

    def test_q_rd_change_resolution(self):
        q = self.c.issues(rule="Q_RD_CHANGE", lineage="АОСР-2")[0]["id"]
        silent_run(self.c, "Q_RD_CHANGE", ["АОСР-2"])
        self.assertEqual(self.status(q), "открыто")
        with self.c.s.tx("t", "тест"):
            it = self.c.s.one("SELECT id FROM approval_item")["id"]
            self.c.s.update("approval_item", it, {"in_rd": "да"})
        silent_run(self.c, "Q_RD_CHANGE", ["АОСР-2"])
        self.assertEqual(self.status(q), "не_воспроизводится")

    def test_no_regression_on_control_set(self):
        d = self.c.export()
        ref = json.loads((H.ROOT / "test_results" / "p0.1" / "demo" / "export_итог" / "04_Свод_замечаний.json")
                         .read_text(encoding="utf-8"))
        self.assertTrue(S.id_stability(ref, d)["стабильно"])
        sv = S.score(d, CC.GOLD)["сводка"]
        self.assertEqual((sv["TP"], sv["FN"], sv["FP"], sv["пересерьёзность"], sv["неверный_класс"]), (10, 1, 0, 0, 0))
        for _ in range(2):  # повторные прогоны не закрывают и не переоткрывают
            for st in (self.c.cross(), self.c.rules()):
                self.assertEqual((st["новых"], st["устранено"], st["не_воспроизводится"], st["требует_повторной_проверки"]),
                                 (0, 0, 0, 0), st)


class A02_FixReview(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)
        self.s = self.c.s
        self.p = {"rule": "AGENT_FIXCHK", "kind": "discrepancy", "docs": ["АОСР-4", "РД-ЛИСТ7"], "field": "п3.материал",
                  "subject": "лента_сигнальная", "attribute": "марка", "facts": ["a4-lse", "rd-lse"],
                  "title": "Марка ленты", "fix_text": "Уточнить фактически уложенную марку", "fix_values": ["rd-lse"]}
        FI.submit_agent_proposals(self.s, [copy.deepcopy(self.p)], "агент")
        self.iid = self.s.one("SELECT id FROM issue WHERE rule='AGENT_FIXCHK'")["id"]
        FI.review(self.s, self.iid, "критик", "НЕ_ОПРОВЕРГНУТО", "факты и исправление проверены")

    def tearDown(self):
        self.c.close()

    def resubmit(self, **kw):
        p = copy.deepcopy(self.p)
        p.update(kw)
        FI.submit_agent_proposals(self.s, [p], "агент")
        return self.s.get("issue", self.iid)

    def test_same_fix_and_whitespace_keep_admission(self):
        self.assertEqual(G.admit(self.s, self.resubmit())[0], 1)
        self.assertEqual(G.admit(self.s, self.resubmit(fix_text="  Уточнить   фактически уложенную марку ")), (1, []))

    def test_changed_fix_text_needs_new_review_facts_still_confirmed(self):
        i = self.resubmit(fix_text="Заменить ленту на ЛСЭ-150")
        self.assertEqual(i["klass"], "РАСХОЖДЕНИЕ")  # подтверждение фактов сохранено
        sec, why = G.admit(self.s, i)
        self.assertIsNone(sec)
        self.assertTrue(any("исправление изменено" in w for w in why), why)
        st = [x for x in self.c.export()["замечания"] if x["ID"] == self.iid][0]["проверка"]["критик"]
        self.assertEqual((st["факты_подтверждены"], st["исправление_проверено"]), (True, False))
        self.assertTrue(self.s.q("SELECT * FROM issue_history WHERE issue_id=? AND field='применимость_исправления_review'",
                                 (self.iid,)))
        FI.review(self.s, self.iid, "критик", "НЕ_ОПРОВЕРГНУТО", "проверено новое исправление")
        self.assertEqual(G.admit(self.s, self.s.get("issue", self.iid))[0], 1)
        self.assertEqual(len(self.s.q("SELECT id FROM issue WHERE rule='AGENT_FIXCHK'")), 1)

    def test_changed_fix_values_need_new_review(self):
        i = self.resubmit(fix_values=["a4-lse"])
        sec, why = G.admit(self.s, i)
        self.assertIsNone(sec)

    def test_critical_decision_bound_to_fix(self):
        with self.s.tx("t", "тест"):
            self.s.update("issue", self.iid, {"priority": "критическое"})
        FI.decide(self.s, self.iid, "инженер", "ПОДТВЕРЖДЕНО", "сверено", "01.11.2026")
        self.p["priority"] = "критическое"
        i = self.resubmit()
        self.assertEqual(G.admit(self.s, i)[0], 1)
        i = self.resubmit(fix_text="Иное исправление")
        FI.review(self.s, self.iid, "критик", "НЕ_ОПРОВЕРГНУТО", "новое исправление проверено")
        sec, why = G.admit(self.s, self.s.get("issue", self.iid))
        self.assertIsNone(sec)
        self.assertTrue(any("решения инженера" in w for w in why), why)

    def test_core_rule_technical_priority_unaffected(self):
        lse = self.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]
        self.assertEqual(G.admit(self.s, lse)[0], 1)


if __name__ == "__main__":
    unittest.main()
