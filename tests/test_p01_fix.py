"""Регрессионные тесты P0.1-FIX: собственные дополнения к пяти независимым тестам аудита
(tests/test_audit_regressions.py, файл аудитора без изменений). Все данные синтетические."""
import json, unittest
import helpers as H
from helpers import CC
from pto_core import findings as FI, gates as G, facts as F, scoring as S
from pto_core.util import PtoError


def _sub(c, **kw):
    d = {"rule": "AGENT_FIX", "kind": "discrepancy", "docs": ["АОСР-4", "РД-ЛИСТ7"], "field": "п3.материал",
         "subject": "лента_сигнальная", "attribute": "марка", "facts": ["a4-lse", "rd-lse"], "conclusion": "C1",
         "title": "т"}
    d.update(kw)
    FI.submit_agent_proposals(c.s, [d], "агент")
    return c.s.one("SELECT * FROM issue WHERE rule=?", (d["rule"],))


def _ev_fact(c, key, doc, subject, attr, value, method="текстовый_слой", page=1, zone="z", flags=("ВИДИМОСТЬ_ПРОВЕРЕНА",),
             field="z"):
    with c.s.tx("t", "тест"):
        if method == "текстовый_слой":
            F.add_text_block(c.s, {"key": "tb-" + key, "doc": doc, "page": page, "zone": zone, "text_raw": value,
                                   "method": method, "flags": list(flags), "field_path": field})
        F.add_evidence(c.s, {"key": "ev-" + key, "doc": doc, "page": page, "zone": zone, "quote_raw": value,
                             "method": method, **({"text_block": "tb-" + key} if method == "текстовый_слой" else {})})
        F.add_fact(c.s, {"key": key, "doc": doc, "subject": subject, "attribute": attr, "value_raw": value,
                         "evidence": ["ev-" + key], "link_level": 2, "link_basis": "позиция", "field_path": field})


class D01_EqualValues(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)

    def tearDown(self):
        self.c.close()

    def test_equal_codes_with_different_spelling_rejected(self):
        """«ЛСЭ-400» (РД) и «ЛСЭ-400» (ИС) — равны; «ЛСЭ300» и «ЛСЭ-300» (смета) — равны после нормализации."""
        self.assertIsNone(_sub(self.c, rule="AGENT_EQ1", facts=["rd-lse", "is-lse"], docs=["РД-ЛИСТ7", "ИС-1"],
                               field="разрез А-А"))
        self.assertIsNone(_sub(self.c, rule="AGENT_EQ2", facts=["a4-lse", "est-lse"], docs=["АОСР-4", "СМЕТА"]))
        self.assertEqual(len(self.c.s.q("SELECT * FROM rejected WHERE reason LIKE 'значения равны%'")), 2)

    def test_equal_via_cli_json(self):
        import tempfile, os
        d = tempfile.mkdtemp()
        p = os.path.join(d, "p.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump([{"rule": "AGENT_CLI_EQ", "kind": "discrepancy", "docs": ["РД-ЛИСТ7", "ИС-1"], "field": "разрез А-А",
                        "subject": "лента_сигнальная", "attribute": "марка", "facts": ["rd-lse", "is-lse"],
                        "conclusion": "C3", "title": "равные"}], f, ensure_ascii=False)
            # поле якоря — поле одного из фактов (N02)
        self.c.s.close()
        code, out, err = H.cli("propose-issue", "--case", self.c.case, "--json", p)
        self.c.s = H.Store.open(self.c.case)
        self.assertEqual(code, 0, err)
        self.assertIn('"отклонено": 1', out)
        self.assertIsNone(self.c.s.one("SELECT * FROM issue WHERE rule='AGENT_CLI_EQ'"))

    def test_incomparable_facts_question(self):
        # P0.1-FIX2: факты разных объектов в одном предложении теперь отклоняются целиком (N02) — проверяем это,
        # а несопоставимость проверяем на одном объекте и характеристике с разными областями (акт / весь объект)
        with self.assertRaises(PtoError):
            _sub(self.c, rule="AGENT_MIX", facts=["a4-lse", "cab-nd"], docs=["АОСР-4", "СЕРТ-КАБЕЛЬ"])
        r = _sub(self.c, rule="AGENT_INC", facts=["a4-ssd-q", "rd-ssd-q"], docs=["АОСР-4", "РД-СПЕЦ"], field="п1",
                 subject="труба_ССД_160", attribute="количество")
        self.assertEqual(r["klass"], "ВОПРОС")
        self.assertIn("НЕСОПОСТАВИМО", r["reasons_json"])
        FI.review(self.c.s, r["id"], "критик", "НЕ_ОПРОВЕРГНУТО", "проверено")
        self.assertEqual(self.c.s.get("issue", r["id"])["klass"], "ВОПРОС")  # критик не делает разные объекты сравнимыми

    def test_violation_with_equal_facts_not_downgraded_to_discrepancy(self):
        r = _sub(self.c, rule="AGENT_VEQ", kind="violation", facts=["rd-lse", "is-lse"], docs=["РД-ЛИСТ7", "ИС-1"],
                 basis="ГОСТ-31996", field="разрез А-А")
        FI.review(self.c.s, r["id"], "критик", "НЕ_ОПРОВЕРГНУТО", "проверено")
        self.assertEqual(self.c.s.get("issue", r["id"])["klass"], "ВОПРОС")

    def test_reference_conflict_question(self):
        _ev_fact(self.c, "rd2-lse", "РД-СПЕЦ", "лента_сигнальная", "марка", "ЛСЭ-300", field="спецификация")
        self.c.cross()
        self.assertEqual(len(self.c.issues(rule="CROSS_RD_INTERNAL", attribute="марка")), 1)
        lse = self.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]
        self.assertNotEqual(lse["status"], "открыто")  # акт совпадает с одним из противоречивых значений РД
        with self.c.s.tx("t", "тест"):
            F.add_subject(self.c.s, {"key": "лента_2"})
        _ev_fact(self.c, "rdA", "РД-ЛИСТ7", "лента_2", "марка", "ЛСЭ-400", field="разрез")
        _ev_fact(self.c, "rdB", "РД-СПЕЦ", "лента_2", "марка", "ЛСЭ-300", field="спецификация")
        _ev_fact(self.c, "actX", "АОСР-4", "лента_2", "марка", "ЛСЭ-500", field="п3.материал")
        self.c.cross()
        self.assertEqual(self.c.issues(rule="CROSS_RD", subject="лента_2"), [])
        q = self.c.issues(rule="CROSS_RD_Q", subject="лента_2")
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["klass"], "ВОПРОС")


class D02_ForeignEvidence(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full()

    def tearDown(self):
        self.c.close()

    def test_add_fact_foreign_evidence_rejected(self):
        with self.assertRaises(PtoError) as cm:
            with self.c.s.tx("t", "тест"):
                F.add_fact(self.c.s, {"key": "fe", "doc": "АОСР-1", "subject": "лента_сигнальная", "attribute": "марка",
                                      "value_raw": "ЛСЭ-400", "evidence": ["ev-rd-lse"], "link_level": 2,
                                      "link_basis": "позиция"})
        self.assertIn("другому документу", str(cm.exception))
        self.assertIsNone(self.c.s.one("SELECT id FROM fact WHERE key='fe'"))

    def test_attach_foreign_evidence_rejected(self):
        with self.assertRaises(PtoError):
            with self.c.s.tx("t", "тест"):
                F.attach_evidence(self.c.s, "decl-no", ["ev-a3-decl"])
        self.assertEqual(self.c.s.one("SELECT F FROM fact WHERE key='decl-no'")["F"], 1)

    def test_text_block_of_other_document_rejected(self):
        with self.assertRaises(PtoError):
            with self.c.s.tx("t", "тест"):
                F.add_evidence(self.c.s, {"key": "x", "doc": "АОСР-1", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-400",
                                          "method": "текстовый_слой", "text_block": "tb-rd-lse"})

    def test_page_out_of_document(self):
        with self.assertRaises(PtoError):
            with self.c.s.tx("t", "тест"):
                F.add_evidence(self.c.s, {"key": "x2", "doc": "АОСР-1", "page": 3, "zone": "п3", "quote_raw": "x",
                                          "method": "ocr"})

    def test_compute_F_ignores_foreign_evidence(self):
        ev = self.c.s.one("SELECT id FROM evidence WHERE key='ev-rd-lse'")["id"]
        dv = H.I.current_dv(self.c.s, "АОСР-1")
        self.assertEqual(F.compute_F(self.c.s, "ЛСЭ-400", "code", [ev], [], dv)[0], 0)


class D03_Classification(unittest.TestCase):
    def _exp(self, cls, pr="техническое"):
        return {"замечания": [{"ID": "Z", "статус": "открыто", "временный": False, "класс": cls, "раздел_02": 1,
                               "приоритет": pr, "якорь": {"rule": "X", "lineages": ["A"]}, "причины_недопуска": [],
                               "причины_класса": []}]}

    def test_wrong_class_counts_against_precision(self):
        gold = {"items": [{"id": "G", "match": {"rule": "X"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РЕДАКЦИОННОЕ"}]}
        sv = S.score(self._exp("НАРУШЕНИЕ"), gold)["сводка"]
        self.assertEqual((sv["обнаружено"], sv["TP"], sv["FN"], sv["неверный_класс"]), (1, 0, 1, 1))
        self.assertEqual(sv["точность"], 0.0)
        self.assertEqual(sv["полнота_обнаружения"], 1.0)
        r = S.score(self._exp("РЕДАКЦИОННОЕ"), gold)["сводка"]
        self.assertEqual((r["TP"], r["точность"]), (1, 1.0))

    def test_severity(self):
        gold = {"items": [{"id": "G", "match": {"rule": "X"}, "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ",
                           "expected_priority": "существенное"}]}
        r = S.score(self._exp("РАСХОЖДЕНИЕ", "техническое"), gold)
        self.assertEqual(r["сводка"]["серьёзность_верна"], 0.0)
        self.assertEqual(len(r["неверная_серьёзность"]), 1)

    def test_expected_class_required(self):
        with self.assertRaises(ValueError):
            S.score(self._exp("РАСХОЖДЕНИЕ"), {"items": [{"id": "G", "match": {}, "label": "ИСТИННАЯ_ОШИБКА"}]})


class D04_WeakFixReading(unittest.TestCase):
    def test_editorial_ocr_only_not_closed_and_reliable_fix_closes(self):
        c = H.Case()
        try:
            c.full()
            q = c.issues(rule="TXT_QUOTES", lineage="АОСР-5")[0]["id"]
            c.load({"documents": [{"lineage_key": "АОСР-5", "versions": [{"file": "03_ИД/Комплект_синт.pdf",
                                                                           "page_from": 11, "page_to": 12,
                                                                           "content_fp": "fp:АОСР-5:v2"}]}],
                    "text_blocks": [{"key": "tb-a5-v2", "doc": "АОСР-5", "page": 1, "zone": "п1", "field_path": "п1.текст",
                                     "text_raw": "«Прокладка гофрированных ПНД труб» для прокладки кабеля",
                                     "method": "ocr"}]})
            c.rules()
            self.assertEqual(c.s.get("issue", q)["status"], "открыто")
            c.load({"documents": [{"lineage_key": "АОСР-5", "versions": [{"file": "03_ИД/Комплект_синт.pdf",
                                                                           "page_from": 11, "page_to": 12,
                                                                           "content_fp": "fp:АОСР-5:v3"}]}],
                    "text_blocks": [{"key": "tb-a5-v3", "doc": "АОСР-5", "page": 1, "zone": "п1", "field_path": "п1.текст",
                                     "text_raw": "«Прокладка гофрированных ПНД труб» для прокладки кабеля",
                                     "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}]})
            c.rules()
            self.assertEqual(c.s.get("issue", q)["status"], "устранено")
        finally:
            c.close()

    def test_two_independent_reads_close(self):
        c = H.Case()
        try:
            c.full(second_reading=True)
            iid = c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]
            c.load({"documents": [{"lineage_key": "АОСР-4", "versions": [{"file": "03_ИД/Комплект_синт.pdf", "page_from": 8,
                                                                           "page_to": 9, "content_fp": "v2"}]}],
                    "evidence": [{"key": "o1", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-400", "method": "ocr"},
                                 {"key": "o2", "doc": "АОСР-4", "page": 1, "zone": "п3", "quote_raw": "ЛСЭ-400",
                                  "method": "текстовый_слой"}],  # P0.2.1: слепое чтение моделью не независимо (F1)
                    "facts": [{"key": "fix2", "doc": "АОСР-4", "subject": "лента_сигнальная", "attribute": "марка",
                               "value_raw": "ЛСЭ-400", "evidence": ["o1", "o2"], "field_path": "п3.материал",
                               "link_level": 2, "link_basis": "позиция"}]})
            c.cross()
            self.assertEqual(c.s.get("issue", iid)["status"], "устранено")
        finally:
            c.close()


class D05_Conclusions(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)

    def tearDown(self):
        self.c.close()

    def test_levels_only_from_review_decision(self):
        s = self.c.s
        for rule, concl in (("AGENT_C3", "C3"), ("MANUAL_C2", "C2")):
            r = _sub(self.c, rule=rule, conclusion=concl)
            self.assertEqual(r["klass"], "ВОПРОС", rule)
            self.assertIsNot(G.admit(s, r)[0], 1)
        r = _sub(self.c, rule="AGENT_R")
        FI.review(s, r["id"], "критик", "ОПРОВЕРГНУТО", "найдено изменение РД")
        self.assertEqual(s.get("issue", r["id"])["klass"], "ВОПРОС")
        FI.decide(s, r["id"], "инженер", "ПОДТВЕРЖДЕНО", "сверено с оригиналом", "28.10.2026")
        p = G.current_proposal(s, s.get("issue", r["id"]))  # решение относится к текущему наблюдению (N01)
        self.assertEqual(G.effective_conclusion(s, p, r["id"]), "C3")
        self.assertEqual(G.effective_conclusion(s, {"rule": "AGENT_R", "conclusion": "C1"}, r["id"]), "C1")
        self.assertEqual(s.get("issue", r["id"])["klass"], "РАСХОЖДЕНИЕ")

    def test_forged_core_conclusion(self):
        self.assertEqual(G.effective_conclusion(self.c.s, {"rule": "CROSS_RD", "conclusion": "C2"}), "C1")
        self.assertEqual(G.effective_conclusion(self.c.s, {"rule": "CROSS_RD", "conclusion": "C-det"}), "C-det")
        self.assertEqual(G.effective_conclusion(self.c.s, {"rule": "AGENT_X", "conclusion": "C-det"}), "C1")


class FixNoNewFalseRemarks(unittest.TestCase):
    """После исправлений контрольный комплект даёт прежний результат: без новых ложных, ID прежние."""

    def test(self):
        c = H.Case()
        try:
            d = c.full(second_reading=True)
            r = S.score(d, CC.GOLD)
            sv = r["сводка"]
            self.assertEqual((sv["TP"], sv["FN"], sv["FP"], sv["пересерьёзность"], sv["неверный_класс"]), (10, 1, 0, 0, 0), r)
            self.assertEqual(sv["неразмечено_в_02_р1"], 0)
            ref = json.loads((H.ROOT / "test_results" / "p0.1" / "demo" / "export_итог" / "04_Свод_замечаний.json")
                             .read_text(encoding="utf-8"))
            st = S.id_stability(ref, d)
            self.assertTrue(st["стабильно"], st)
            self.assertEqual({i["ID"]: (i["класс"], i["раздел_02"]) for i in ref["замечания"]},
                             {i["ID"]: (i["класс"], i["раздел_02"]) for i in d["замечания"]})
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
