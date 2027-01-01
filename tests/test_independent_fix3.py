# -*- coding: utf-8 -*-
"""Independent regression tests for Claude PTO 1.4 P0.1-FIX2.
Copy into project tests/ as test_independent_fix3.py; run: py -B -m unittest discover -s tests -p test_independent_fix3.py -v
Expected: BOTH TESTS FAIL on p0.1-fix2 until fixed.
Uses the existing synthetic test fixture only; does not access real ID documents.
"""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import Case
from pto_core import findings as FI, gates as G, intake as I

class AdditionalPrecisionRegressions(unittest.TestCase):
    def setUp(self):
        self.c = Case()
        self.c.full(second_reading=True)

    def tearDown(self):
        self.c.close()

    def test_A01_bad_value_new_version_does_not_close_issue_when_detector_misses(self):
        """F2 proves readability, not that a defect was corrected; a missed detection must not close an issue."""
        old = self.c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]
        self.assertEqual(old["status"], "открыто")
        m = {
            "documents": [{"lineage_key": "АОСР-4", "versions": [{
                "file": "03_ИД/Комплект_синт.pdf", "page_from": 8,
                "page_to": 9, "content_fp": "new-version-same-wrong-value"}]}],
            "text_blocks": [{"key": "tb-bad-v2", "doc": "АОСР-4", "page": 1, "zone": "п3",
                             "field_path": "п3.материал", "text_raw": "п3.материал: ЛСЭ300",
                             "method": "текстовый_слой", "flags": ["ВИДИМОСТЬ_ПРОВЕРЕНА"]}],
            "evidence": [{"key": "ev-bad-v2", "doc": "АОСР-4", "page": 1, "zone": "п3",
                          "quote_raw": "ЛСЭ300", "method": "текстовый_слой", "text_block": "tb-bad-v2"}],
            "facts": [{"key": "bad-v2", "doc": "АОСР-4", "subject": "лента_сигнальная",
                       "attribute": "марка", "value_raw": "ЛСЭ300", "evidence": ["ev-bad-v2"],
                       "field_path": "п3.материал", "link_level": 2, "link_basis": "позиция"}]
        }
        self.c.load(m)
        f = self.c.s.one("SELECT F FROM fact WHERE key='bad-v2'")
        self.assertEqual(f["F"], 2)
        # Simulate a rule missing the issue despite a declared complete scope.
        anchor = __import__('json').loads(old['anchor_json'])
        with self.c.s.tx('test.run', 'test'):
            run_id = I.new_run(self.c.s, 'crosscheck', 'test', {}, {})
        FI.process(self.c.s, run_id, [], {'rules': ['CROSS_RD'], 'lineages': anchor['lineages']}, 'test')
        self.assertNotEqual(self.c.s.get('issue', old['id'])['status'], 'устранено',
          'Bug: the same wrong LSE300 value was verified at F2 but the finding was auto-closed.')

    def test_A02_changed_fix_text_invalidates_prior_reviewer_approval(self):
        """A review of a proposal should not approve changed correction advice without checking it again."""
        p = {"rule": "AGENT_FIX_TEXT_PRECISION", "kind": "discrepancy", "docs": ["АОСР-4", "РД-ЛИСТ7"],
             "field": "п3.материал", "subject": "лента_сигнальная", "attribute": "марка",
             "facts": ["a4-lse", "rd-lse"], "priority": "техническое", "conclusion": "C1",
             "title": "Марка ленты", "fix_text": "Уточнить фактически уложенную марку и согласование"}
        FI.submit_agent_proposals(self.c.s, [p], 'агент')
        iss = self.c.s.one("SELECT * FROM issue WHERE rule='AGENT_FIX_TEXT_PRECISION'")
        FI.review(self.c.s, iss['id'], 'критик', 'НЕ_ОПРОВЕРГНУТО', 'Проверил исходники и предложенное исправление')
        self.assertEqual(G.admit(self.c.s, self.c.s.get('issue', iss['id']))[0], 1)
        changed = copy.deepcopy(p)
        changed['fix_text'] = 'Без обмеров заменить весь кабель на кабель 5х5000'
        FI.submit_agent_proposals(self.c.s, [changed], 'агент')
        self.assertNotEqual(G.admit(self.c.s, self.c.s.get('issue', iss['id']))[0], 1,
          'Bug: an old review still approves a changed corrective instruction.')

if __name__ == '__main__':
    unittest.main(verbosity=2)
