# -*- coding: utf-8 -*-
"""Independent tests 2 for Claude PTO P0.1-FIX.
Copy this file into tests/ in the project's ROOT and run:
  py -B -m unittest tests.test_p01_fix_independent2 -v
Or run directly:
  py -B tests/test_p01_fix_independent2.py
The current P0.1-FIX should fail these tests; target behavior should pass.
"""
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pto_core import findings as FI, gates as G, facts as F, scoring as S
from pto_core.util import PtoError
from helpers import Case


class FreshIndependentRegressionTests(unittest.TestCase):
    def setUp(self):
        self.c = Case()
        self.c.full(second_reading=True)

    def tearDown(self):
        self.c.close()

    def proposal(self, rule, facts, docs=None):
        return {"rule": rule, "kind": "discrepancy",
                "docs": docs or ["АОСР-4", "РД-ЛИСТ7"],
                "field": "п3.материал", "subject": "лента_сигнальная",
                "attribute": "марка", "facts": facts,
                "conclusion": "C1", "priority": "техническое",
                "title": "Проверка марки сигнальной ленты"}

    def test_01_old_review_must_not_confirm_new_observation(self):
        p = self.proposal("AGENT_NEW_OBSERVATION", ["a4-lse", "rd-lse"])
        FI.submit_agent_proposals(self.c.s, [p], "агент")
        iss = self.c.s.one("SELECT * FROM issue WHERE rule='AGENT_NEW_OBSERVATION'")
        FI.review(self.c.s, iss["id"], "критик", "НЕ_ОПРОВЕРГНУТО", "Сверены АОСР-4 и РД")
        self.assertEqual(G.admit(self.c.s, self.c.s.get("issue", iss["id"]))[0], 1)
        # Same document and anchor, but a NEW reliable fact with another value.
        # The former critic did not inspect this new observation/evidence.
        with self.c.s.tx("test", "test"):
            F.add_text_block(self.c.s, {"key": "tb-new-mark", "doc": "АОСР-4", "page": 1,
                                          "zone": "п3", "field_path": "п3.материал", "text_raw": "ЛСЭ-500",
                                          "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
            F.add_evidence(self.c.s, {"key": "ev-new-mark", "doc": "АОСР-4", "page": 1,
                                      "zone": "п3", "quote_raw": "ЛСЭ-500", "method": "текстовый_слой",
                                      "text_block": "tb-new-mark"})
            F.add_fact(self.c.s, {"key": "a4-new-mark", "doc": "АОСР-4",
                                  "subject": "лента_сигнальная", "attribute": "марка", "value_raw": "ЛСЭ-500",
                                  "evidence": ["ev-new-mark"], "field_path": "п3.материал",
                                  "link_level": 2, "link_basis": "позиция"})
        FI.submit_agent_proposals(self.c.s,
                                  [self.proposal("AGENT_NEW_OBSERVATION", ["a4-new-mark", "rd-lse"])], "агент")
        new = self.c.s.get("issue", iss["id"])
        self.assertNotEqual(G.admit(self.c.s, new)[0], 1,
                            "Old review incorrectly validates a NEW observation and its other facts")

    def test_02_anchor_documents_must_agree_with_fact_documents(self):
        p = self.proposal("AGENT_FAKE_DOCS", ["a4-lse", "rd-lse"], ["АОСР-1", "АОСР-2"])
        try:
            FI.submit_agent_proposals(self.c.s, [p], "агент")
        except PtoError:
            return  # Desired: reject wrong source attribution
        iss = self.c.s.one("SELECT * FROM issue WHERE rule='AGENT_FAKE_DOCS'")
        if iss is None:
            return
        FI.review(self.c.s, iss["id"], "критик", "НЕ_ОПРОВЕРГНУТО", "Проверка")
        self.assertNotEqual(G.admit(self.c.s, self.c.s.get("issue", iss["id"]))[0], 1,
                            "Facts of AOCR-4/RD were attributed to AOCR-1/AOCR-2")

    def test_03_one_issue_cannot_confirm_two_independent_gold_errors(self):
        export = {"замечания": [{"ID": "Z-1", "статус": "открыто", "временный": False,
                                 "класс": "РАСХОЖДЕНИЕ", "раздел_02": 1, "приоритет": "техническое",
                                 "якорь": {"rule": "R", "lineages": ["L"]},
                                 "причины_недопуска": [], "причины_класса": []}]}
        gold = {"items": [{"id": "G1", "match": {"rule": "R"},
                           "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
                          {"id": "G2", "match": {"rule": "R"},
                           "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"}]}
        try:
            result = S.score(export, gold)["сводка"]
        except ValueError:
            return  # Desired: reject ambiguous gold, require unique matching
        self.assertLessEqual(result["TP"], 1,
                             "One actual issue has incorrectly counted as two true positives")
        self.assertGreaterEqual(result["FN"], 1)

    def test_04_evidence_zone_must_match_source_text_block(self):
        with self.c.s.tx("test", "test"):
            F.add_text_block(self.c.s, {"key": "tb-zone", "doc": "АОСР-4", "page": 1,
                                          "zone": "ZONE_A", "field_path": "п3", "text_raw": "ЛСЭ-300",
                                          "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]})
            try:
                F.add_evidence(self.c.s, {"key": "ev-zone", "doc": "АОСР-4", "page": 1,
                                          "zone": "ZONE_B", "quote_raw": "ЛСЭ-300",
                                          "method": "текстовый_слой", "text_block": "tb-zone"})
            except PtoError:
                return  # Desired: reject wrong zone
            fid = F.add_fact(self.c.s, {"key": "f-zone", "doc": "АОСР-4", "subject": "лента_сигнальная",
                                         "attribute": "марка", "value_raw": "ЛСЭ-300", "evidence": ["ev-zone"],
                                         "field_path": "п3", "link_level": 2, "link_basis": "позиция"})
        self.assertLess(self.c.s.get("fact", fid)["F"], 2,
                        "A quote from ZONE_A should not prove an occurrence at ZONE_B")

    def test_05_two_methods_from_one_text_block_are_not_independent(self):
        with self.c.s.tx("test", "test"):
            F.add_text_block(self.c.s, {"key": "tb-one", "doc": "АОСР-4", "page": 1,
                                          "zone": "Z", "field_path": "п3", "text_raw": "ЛСЭ-300",
                                          "method": "текстовый_слой"})
            F.add_evidence(self.c.s, {"key": "ev-text", "doc": "АОСР-4", "page": 1,
                                      "zone": "Z", "quote_raw": "ЛСЭ-300",
                                      "method": "текстовый_слой", "text_block": "tb-one"})
            try:
                F.add_evidence(self.c.s, {"key": "ev-pretend-ocr", "doc": "АОСР-4", "page": 1,
                                          "zone": "Z", "quote_raw": "ЛСЭ-300", "method": "ocr",
                                          "text_block": "tb-one"})
            except PtoError:
                return  # Desired: do not treat one text block as two independent reads
            fid = F.add_fact(self.c.s, {"key": "f-read", "doc": "АОСР-4", "subject": "лента_сигнальная",
                                         "attribute": "марка", "value_raw": "ЛСЭ-300",
                                         "evidence": ["ev-text", "ev-pretend-ocr"],
                                         "field_path": "п3", "link_level": 2, "link_basis": "позиция"})
        self.assertLess(self.c.s.get("fact", fid)["F"], 2,
                        "Two claimed methods reference the SAME input text block, not two readings")


if __name__ == "__main__":
    unittest.main(verbosity=2)
