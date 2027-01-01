"""Регрессионные тесты P0.1-FIX2: собственные положительные и отрицательные случаи к N01–N05
(tests/test_p01_fix_independent2.py — файл аудитора без изменений) и обходы, найденные самопроверкой (S01–S07).
Все данные синтетические."""
import json, unittest
import helpers as H
from helpers import CC
from pto_core import findings as FI, gates as G, facts as F, scoring as S
from pto_core.util import PtoError


def prop(rule, facts, docs=("АОСР-4", "РД-ЛИСТ7"), **kw):
    d = {"rule": rule, "kind": "discrepancy", "docs": list(docs), "field": "п3.материал", "subject": "лента_сигнальная",
         "attribute": "марка", "facts": facts, "conclusion": "C1", "title": "марка ленты"}
    d.update(kw)
    return d


def tb_ev_fact(s, key, doc, value, zone="п3", field="п3.материал", subject="лента_сигнальная", attr="марка",
               method="текстовый_слой", flags=("ВИДИМОСТЬ_ПРОВЕРЕНА",), page=1):
    H.add_block(s, {"key": "tb-" + key, "doc": doc, "page": page, "zone": zone, "field_path": field, "text_raw": value,
                    "method": method, "flags": list(flags)})  # P0.2.1: через зарегистрированные запуски (helpers.add_block)
    F.add_evidence(s, {"key": "ev-" + key, "doc": doc, "page": page, "zone": zone, "quote_raw": value, "method": method,
                       "text_block": "tb-" + key})
    F.add_fact(s, {"key": key, "doc": doc, "subject": subject, "attribute": attr, "value_raw": value,
                   "evidence": ["ev-" + key], "field_path": field, "link_level": 2, "link_basis": "позиция"})


class Base(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)
        self.s = self.c.s

    def tearDown(self):
        self.c.close()

    def issue(self, rule):
        return self.s.one("SELECT * FROM issue WHERE rule=?", (rule,))


class N01_ReviewBoundToObservation(Base):
    def test_same_material_keeps_review_new_material_needs_new_review(self):
        FI.submit_agent_proposals(self.s, [prop("AGENT_N01", ["a4-lse", "rd-lse"])], "агент")
        iid = self.issue("AGENT_N01")["id"]
        FI.review(self.s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "акт и РД различаются")
        self.assertEqual(G.admit(self.s, self.s.get("issue", iid))[0], 1)
        # тот же материал повторно — Review остаётся в силе (ID и допуск сохраняются)
        FI.submit_agent_proposals(self.s, [prop("AGENT_N01", ["a4-lse", "rd-lse"])], "агент")
        self.assertEqual(G.admit(self.s, self.s.get("issue", iid))[0], 1)
        rv = self.s.one("SELECT * FROM review WHERE issue_id=?", (iid,))
        self.assertTrue(rv["obs_id"] and rv["material_fp"])
        # новый материал — прежний Review не действует, ID тот же; после нового Review допуск восстановлен
        with self.s.tx("t", "тест"):
            tb_ev_fact(self.s, "a4-new", "АОСР-4", "ЛСЭ-500")
        FI.submit_agent_proposals(self.s, [prop("AGENT_N01", ["a4-new", "rd-lse"])], "агент")
        i2 = self.s.get("issue", iid)
        self.assertEqual(i2["klass"], "ВОПРОС")
        self.assertNotEqual(G.admit(self.s, i2)[0], 1)
        self.assertTrue(self.s.q("SELECT * FROM issue_history WHERE issue_id=? AND field='применимость_review'", (iid,)))
        FI.review(self.s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "проверено новое наблюдение")
        self.assertEqual(G.admit(self.s, self.s.get("issue", iid))[0], 1)
        self.assertEqual(len(self.s.q("SELECT * FROM issue WHERE rule='AGENT_N01'")), 1)

    def test_evidence_change_invalidates_core_issue_review(self):
        """Правило ядра (C-det) с приоритетом «существенное»: допуск требует Review текущего материала;
        изменение доказательств (второе чтение) делает прежний Review неприменимым."""
        c = H.Case()
        try:
            c.full()
            s = c.s
            iid = c.issues(rule="CROSS_QD", lineage="АОСР-6", attribute="нд")[0]["id"]
            with s.tx("t", "тест"):
                s.update("issue", iid, {"priority": "существенное"})
            FI.review(s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "акт и сертификат")
            self.assertEqual(G.admit(s, s.get("issue", iid))[0], 1)
            c.cross()  # повтор без изменений — Review в силе
            with s.tx("t", "тест"):
                s.update("issue", iid, {"priority": "существенное"})
            self.assertEqual(G.admit(s, s.get("issue", iid))[0], 1)
            with s.tx("t", "тест"):
                F.add_evidence(s, {"key": "ev-cab-blind", "doc": "СЕРТ-КАБЕЛЬ", "page": 1, "zone": "нд",
                                   "quote_raw": "ГОСТ 31996-2012", "method": "визуально_модель_слепое"})
                F.attach_evidence(s, "cab-nd", ["ev-cab-blind"])
            sec, why = G.admit(s, s.get("issue", iid))
            self.assertIsNone(sec)
            self.assertTrue(any("прежней редакции" in w for w in why), why)
        finally:
            c.close()

    def test_negative_verdict_persists_after_change(self):
        FI.submit_agent_proposals(self.s, [prop("AGENT_N01N", ["a4-lse", "rd-lse"])], "агент")
        iid = self.issue("AGENT_N01N")["id"]
        FI.review(self.s, iid, "критик", "НЕ_ОПРОВЕРГНУТО", "ок")
        FI.review(self.s, iid, "критик2", "ОПРОВЕРГНУТО", "есть изменение РД")
        with self.s.tx("t", "тест"):
            tb_ev_fact(self.s, "a4-x", "АОСР-4", "ЛСЭ-600")
        FI.submit_agent_proposals(self.s, [prop("AGENT_N01N", ["a4-x", "rd-lse"])], "агент")
        sec, why = G.admit(self.s, self.s.get("issue", iid))
        self.assertNotEqual(sec, 1)

    def test_decision_bound_to_observation(self):
        FI.submit_agent_proposals(self.s, [prop("AGENT_DC", ["a4-lse", "rd-lse"])], "агент")
        iid = self.issue("AGENT_DC")["id"]
        FI.decide(self.s, iid, "инженер", "ПОДТВЕРЖДЕНО", "сверено", "28.10.2026")
        self.assertEqual(self.s.get("issue", iid)["klass"], "РАСХОЖДЕНИЕ")
        with self.s.tx("t", "тест"):
            tb_ev_fact(self.s, "a4-y", "АОСР-4", "ЛСЭ-700")
        FI.submit_agent_proposals(self.s, [prop("AGENT_DC", ["a4-y", "rd-lse"])], "агент")
        self.assertEqual(self.s.get("issue", iid)["klass"], "ВОПРОС")

    def test_self_review_rejected(self):
        FI.submit_agent_proposals(self.s, [prop("AGENT_SELF", ["a4-lse", "rd-lse"])], "агент")
        iid = self.issue("AGENT_SELF")["id"]
        with self.assertRaises(PtoError):
            FI.review(self.s, iid, "агент", "НЕ_ОПРОВЕРГНУТО", "сам себя")
        with self.assertRaises(PtoError):
            FI.decide(self.s, iid, "агент", "ПОДТВЕРЖДЕНО", "сам себя", "28.10.2026")


class N02_AnchorBinding(Base):
    def test_negative(self):
        cases = [
            prop("AGENT_A1", ["a4-lse", "rd-lse"], docs=["АОСР-1", "АОСР-2"]),          # чужие документы
            prop("AGENT_A2", ["a4-lse", "rd-lse"], docs=["АОСР-4"]),                    # не хватает РД
            prop("AGENT_A3", ["a4-lse", "rd-lse"], subject="кабель_КЛ1"),               # чужой объект
            prop("AGENT_A4", ["a4-lse", "rd-lse"], attribute="нд"),                     # чужая характеристика
            prop("AGENT_A5", ["a4-lse", "rd-lse"], field="п7"),                         # поле не из фактов
            prop("AGENT_A6", ["a4-lse", "cab-nd"], docs=["АОСР-4", "СЕРТ-КАБЕЛЬ"], subject="", attribute=""),
            prop("AGENT_A7", [], kind="discrepancy"),                                    # нет фактов
        ]
        for p in cases:
            with self.assertRaises(PtoError, msg=p["rule"]):
                FI.submit_agent_proposals(self.s, [p], "агент")
        self.assertEqual(self.s.q("SELECT * FROM issue WHERE rule LIKE 'AGENT_A%'"), [])

    def test_positive_context_docs_and_derived_subject(self):
        p = prop("AGENT_OK", ["a4-lse", "rd-lse"], subject="", attribute="", context_docs=["ИС-1", "СМЕТА"])
        FI.submit_agent_proposals(self.s, [p], "агент")
        i = self.issue("AGENT_OK")
        a = json.loads(i["anchor_json"])
        self.assertEqual(a["lineages"], ["АОСР-4", "РД-ЛИСТ7"])  # контекст в якорь не входит
        self.assertEqual((a["subject"], a["attribute"]), ("лента_сигнальная", "марка"))

    def test_superseded_fact_rejected(self):
        self.c.load({"documents": [{"lineage_key": "АОСР-4", "versions": [{"file": "03_ИД/Комплект_синт.pdf",
                                                                            "page_from": 8, "page_to": 9,
                                                                            "content_fp": "fp:АОСР-4:v2"}]}]})
        with self.assertRaises(PtoError):
            FI.submit_agent_proposals(self.s, [prop("AGENT_OLD", ["a4-lse", "rd-lse"])], "агент")


class N03_Scoring(unittest.TestCase):
    def _i(self, iid, rule, lin="L", field=""):
        return {"ID": iid, "статус": "открыто", "временный": False, "класс": "РАСХОЖДЕНИЕ", "раздел_02": 1,
                "приоритет": "техническое", "якорь": {"rule": rule, "lineages": [lin], "field": field},
                "причины_недопуска": [], "причины_класса": []}

    def test_identical_masks_rejected(self):
        gold = {"items": [{"id": "G1", "match": {"rule": "R"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
                          {"id": "G2", "match": {"rule": "R"}, "label": "ЛОЖНОЕ"}]}
        with self.assertRaises(ValueError):
            S.score({"замечания": []}, gold)
        with self.assertRaises(ValueError):
            S.score({"замечания": []}, {"items": [{"id": "G1", "match": {"rule": "A"}, "label": "ЛОЖНОЕ"},
                                                  {"id": "G1", "match": {"rule": "B"}, "label": "ЛОЖНОЕ"}]})

    def test_overlap_one_to_one(self):
        exp = {"замечания": [self._i("Z1", "R", field="a")]}
        gold = {"items": [{"id": "G1", "match": {"rule": "R"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
                          {"id": "G2", "match": {"rule": "R", "field": "a"}, "label": "ИСТИННАЯ_ОШИБКА",
                           "expected_class": "РАСХОЖДЕНИЕ"}]}
        r = S.score(exp, gold)
        sv = r["сводка"]
        self.assertEqual((sv["TP"], sv["FN"], sv["коллизий"], sv["сопоставление_однозначно"]), (1, 1, 1, False))
        self.assertIn("уже засчитано", r["FN"][0]["как"])
        self.assertLess(sv["полнота"], 1.0)

    def test_matching_finds_optimal_assignment(self):
        # Z1 подходит под G1 и G2, Z2 — только под G1: оптимально G1→Z2, G2→Z1 (TP = 2)
        exp = {"замечания": [self._i("Z1", "R", field="a"), self._i("Z2", "R", field="b")]}
        gold = {"items": [{"id": "G1", "match": {"rule": "R"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
                          {"id": "G2", "match": {"rule": "R", "field": "a"}, "label": "ИСТИННАЯ_ОШИБКА",
                           "expected_class": "РАСХОЖДЕНИЕ"}]}
        sv = S.score(exp, gold)["сводка"]
        self.assertEqual((sv["TP"], sv["FN"]), (2, 0))

    def test_true_and_false_label_collision_reported(self):
        exp = {"замечания": [self._i("Z1", "R", field="a")]}
        gold = {"items": [{"id": "G1", "match": {"rule": "R"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
                          {"id": "G2", "match": {"field": "a"}, "label": "ЛОЖНОЕ"}]}
        r = S.score(exp, gold)
        self.assertEqual(r["коллизии"][0]["метки"], ["ИСТИННАЯ_ОШИБКА", "ЛОЖНОЕ"])
        self.assertFalse(r["сводка"]["сопоставление_однозначно"])
        self.assertEqual(r["сводка"]["FP"], 1)


class N04_N05_Reads(Base):
    def test_zone_and_method_must_match_block(self):
        with self.s.tx("t", "тест"):
            F.add_text_block(self.s, {"key": "tbz", "doc": "АОСР-4", "page": 1, "zone": "A", "text_raw": "ЛСЭ-300",
                                      "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
        for ev in ({"zone": "B", "method": "текстовый_слой"}, {"zone": "A", "method": "ocr"},
                   {"zone": "A", "method": "визуально_модель_слепое"}):
            with self.assertRaises(PtoError, msg=str(ev)):
                with self.s.tx("t", "тест"):
                    F.add_evidence(self.s, {"key": "e-" + ev["zone"] + ev["method"], "doc": "АОСР-4", "page": 1,
                                            "quote_raw": "ЛСЭ-300", "text_block": "tbz", **ev})

    def test_field_specific_block(self):
        with self.s.tx("t", "тест"):
            H.add_block(self.s, {"key": "tbf", "doc": "АОСР-4", "page": 1, "zone": "п3", "field_path": "п3.документ",
                                 "text_raw": "ЛСЭ-300", "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})  # P0.2.1: через зарегистрированные запуски (helpers.add_block)
            F.add_evidence(self.s, {"key": "evf", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-300",
                                    "method": "текстовый_слой", "text_block": "tbf"})
        with self.assertRaises(PtoError):
            with self.s.tx("t", "тест"):
                F.add_fact(self.s, {"key": "ff", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                                    "value_raw": "ЛСЭ-300", "evidence": ["evf"], "field_path": "п3.материал",
                                    "link_level": 2, "link_basis": "позиция"})
        with self.s.tx("t", "тест"):  # вложенное поле совместимо
            F.add_fact(self.s, {"key": "ff2", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                                "value_raw": "ЛСЭ-300", "evidence": ["evf"], "field_path": "п3.документ.номер",
                                "link_level": 2, "link_basis": "позиция"})
        self.assertEqual(self.s.one("SELECT F FROM fact WHERE key='ff2'")["F"], 2)

    def test_real_independent_reads_give_F2(self):
        with self.s.tx("t", "тест"):
            H.add_block(self.s, {"key": "tbr", "doc": "АОСР-4", "page": 1, "zone": "R", "text_raw": "ЛСЭ-300",
                                 "method": "текстовый_слой"})  # P0.2.1: через зарегистрированные запуски (helpers.add_block)
            F.add_evidence(self.s, {"key": "evr1", "doc": "АОСР-4", "page": 1, "zone": "R", "quote_raw": "ЛСЭ-300",
                                    "method": "текстовый_слой", "text_block": "tbr"})
            H.add_ev(self.s, {"key": "evr2", "doc": "АОСР-4", "page": 1, "zone": "R", "quote_raw": "ЛСЭ-300",
                              "method": "ocr"})
            F.add_fact(self.s, {"key": "fr", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                                "value_raw": "ЛСЭ-300", "evidence": ["evr1"], "link_level": 2, "link_basis": "позиция"})
        self.assertEqual(self.s.one("SELECT F FROM fact WHERE key='fr'")["F"], 1)
        with self.s.tx("t", "тест"):
            F.attach_evidence(self.s, "fr", ["evr2"])
        self.assertEqual(self.s.one("SELECT F FROM fact WHERE key='fr'")["F"], 2)

    def test_defense_in_depth_one_block_two_methods_in_stored_data(self):
        """Даже если в базе оказались два доказательства разных методов на одном блоке (обход проверки ввода),
        расчёт F считает их одним чтением."""
        with self.s.tx("t", "тест"):
            F.add_text_block(self.s, {"key": "tbd", "doc": "АОСР-4", "page": 1, "zone": "D", "text_raw": "ЛСЭ-300",
                                      "method": "текстовый_слой"})
            F.add_evidence(self.s, {"key": "d1", "doc": "АОСР-4", "page": 1, "zone": "D", "quote_raw": "ЛСЭ-300",
                                    "method": "текстовый_слой", "text_block": "tbd"})
            F.add_evidence(self.s, {"key": "d2", "doc": "АОСР-4", "page": 1, "zone": "D", "quote_raw": "ЛСЭ-300",
                                    "method": "ocr"})
            tbid = self.s.one("SELECT id FROM text_block WHERE key='tbd'")["id"]
            self.s.update("evidence", self.s.one("SELECT id FROM evidence WHERE key='d2'")["id"], {"text_block_id": tbid})
            ids = [self.s.one("SELECT id FROM evidence WHERE key=?", (k,))["id"] for k in ("d1", "d2")]
        dv = H.I.current_dv(self.s, "АОСР-4")
        self.assertEqual(F.compute_F(self.s, "ЛСЭ-300", "code", ids, [], dv, "")[0], 1)

    def test_two_evidence_one_block_same_method_is_one_read(self):
        with self.s.tx("t", "тест"):
            F.add_text_block(self.s, {"key": "tbo", "doc": "АОСР-4", "page": 1, "zone": "O", "text_raw": "ЛСЭ-300 ЛСЭ-300",
                                      "method": "ocr"})
            for k in ("o1", "o2"):
                F.add_evidence(self.s, {"key": k, "doc": "АОСР-4", "page": 1, "zone": "O", "quote_raw": "ЛСЭ-300",
                                        "method": "ocr", "text_block": "tbo"})
            F.add_fact(self.s, {"key": "fo", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                                "value_raw": "ЛСЭ-300", "evidence": ["o1", "o2"], "link_level": 2, "link_basis": "позиция"})
        self.assertEqual(self.s.one("SELECT F FROM fact WHERE key='fo'")["F"], 1)


class SelfReview(Base):
    def test_S01_fact_level_visibility_flag_does_not_give_F2(self):
        with self.s.tx("t", "тест"):
            F.add_evidence(self.s, {"key": "sv", "doc": "АОСР-4", "page": 1, "zone": "s", "quote_raw": "ЛСЭ-300",
                                    "method": "текстовый_слой"})
            F.add_fact(self.s, {"key": "fsv", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                                "value_raw": "ЛСЭ-300", "evidence": ["sv"], "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"],
                                "link_level": 2, "link_basis": "позиция"})
        self.assertEqual(self.s.one("SELECT F FROM fact WHERE key='fsv'")["F"], 1)

    def test_S02_quote_absent_from_block_rejected(self):
        with self.assertRaises(PtoError):
            with self.s.tx("t", "тест"):
                F.add_evidence(self.s, {"key": "sq", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-999",
                                        "method": "текстовый_слой", "text_block": "tb-a4-lse"})

    def test_S03_human_requires_verifier_and_scan_requires_page(self):
        with self.assertRaises(PtoError):
            with self.s.tx("t", "тест"):
                F.add_evidence(self.s, {"key": "h1", "doc": "АОСР-4", "page": 1, "zone": "z", "quote_raw": "x",
                                        "method": "человек"})
        with self.assertRaises(PtoError):
            with self.s.tx("t", "тест"):
                F.add_evidence(self.s, {"key": "h2", "doc": "АОСР-4", "zone": "z", "quote_raw": "x", "method": "ocr"})
        with self.s.tx("t", "тест"):
            F.add_evidence(self.s, {"key": "h3", "doc": "АОСР-4", "page": 1, "zone": "z", "quote_raw": "ЛСЭ-300",
                                    "method": "человек", "verified_by": "инженер ПТО"})
        self.assertIn("инженер ПТО", self.s.one("SELECT note FROM evidence WHERE key='h3'")["note"])

    def test_S04_fix_value_of_other_subject_rejected(self):
        with self.assertRaises(PtoError):
            FI.submit_agent_proposals(self.s, [prop("AGENT_FIXV", ["a4-lse", "rd-lse"], fix_values=["cab-nd"])], "агент")

    def test_S05_absence_needs_one_doc_and_field(self):
        for docs, field in ((["АОСР-5", "АОСР-6"], "доп"), (["АОСР-5"], "")):
            with self.assertRaises(PtoError):
                FI.submit_agent_proposals(self.s, [{"rule": "AGENT_ABS", "kind": "absence", "docs": docs, "field": field,
                                                    "title": "нет строки"}], "агент")

    def test_S06_rerun_keeps_ids_and_no_new_false_remarks(self):
        ref = json.loads((H.ROOT / "test_results" / "p0.1" / "demo" / "export_итог" / "04_Свод_замечаний.json")
                         .read_text(encoding="utf-8"))
        d = self.c.export()
        self.assertTrue(S.id_stability(ref, d)["стабильно"])
        self.assertEqual({i["ID"]: (i["класс"], i["раздел_02"]) for i in ref["замечания"]},
                         {i["ID"]: (i["класс"], i["раздел_02"]) for i in d["замечания"]})
        sv = S.score(d, CC.GOLD)["сводка"]
        self.assertEqual((sv["TP"], sv["FP"], sv["пересерьёзность"], sv["неверный_класс"], sv["коллизий"]),
                         (10, 0, 0, 0, 0))

    def test_S07_dismissed_issue_material_change_noted(self):
        lse = self.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]
        FI.decide(self.s, lse, "инженер", "ОТКЛОНЕНО", "ошибка извлечения", "28.10.2026")
        with self.s.tx("t", "тест"):
            F.add_evidence(self.s, {"key": "rd-blind", "doc": "РД-ЛИСТ7", "page": 1, "zone": "разрез",
                                    "quote_raw": "ЛСЭ-400", "method": "ocr"})
            F.attach_evidence(self.s, "rd-lse", ["rd-blind"])
        self.c.cross()
        self.assertEqual(self.s.get("issue", lse)["status"], "снято")  # решение инженера сохраняется
        self.assertTrue(self.s.q("SELECT * FROM issue_history WHERE issue_id=? AND field='применимость_decision'", (lse,)))


if __name__ == "__main__":
    unittest.main()
