# -*- coding: utf-8 -*-
"""Дополнительный регрессионный тест для Claude ПТО P0.1-FIX3.
Скопируйте в tests/test_independent_fix4.py, запустите:
    py -B -m unittest discover -s tests -p test_independent_fix4.py -v
Содержит только синтетические данные из штатного tests/helpers.py.
"""
import json
import unittest
from helpers import Case
from pto_core import resolution as R, findings as FI, intake as I


class ApprovalResolutionRegression(unittest.TestCase):
    def setUp(self):
        self.c = Case()
        self.c.full(second_reading=True)
        self.issue = self.c.issues(rule="Q_RD_CHANGE", lineage="АОСР-2")[0]
        self.anchor = json.loads(self.issue["anchor_json"])

    def tearDown(self):
        self.c.close()

    def silent_repeat(self):
        with self.c.s.tx("synthetic.test", "тест"):
            rid = I.new_run(self.c.s, "crosscheck", "тест", {}, {})
        FI.process(self.c.s, rid, [], {"rules": ["Q_RD_CHANGE"], "lineages": self.anchor["lineages"]}, "тест")
        return self.c.s.get("issue", self.issue["id"])

    def test_no_approved_item_cannot_prove_change_in_rd(self):
        """Нет ни одного согласованного пункта: вопрос не может считаться закрытым как 'внесено в РД'."""
        with self.c.s.tx("synthetic.test", "тест"):
            for ai in self.c.s.q("SELECT id FROM approval_item"):
                self.c.s.update("approval_item", ai["id"], {"decision": "отказано", "in_rd": "нет"})
        result, explanation = R.verify(self.c.s, self.issue, self.anchor)
        self.assertNotEqual(result, "УСТРАНЕНО", explanation)
        issue_after = self.silent_repeat()
        self.assertNotIn(issue_after["status"], ("устранено", "не_воспроизводится"))

    def test_approved_item_without_documented_change_stays_open(self):
        """Согласование есть, но изменение РД не подтверждено."""
        result, _ = R.verify(self.c.s, self.issue, self.anchor)
        self.assertNotEqual(result, "УСТРАНЕНО")

    def test_approved_item_with_documented_change_can_close(self):
        """Положительный контроль — действующее согласование внесено в РД."""
        with self.c.s.tx("synthetic.test", "тест"):
            for ai in self.c.s.q("SELECT id FROM approval_item"):
                self.c.s.update("approval_item", ai["id"], {"in_rd": "да"})
        result, explanation = R.verify(self.c.s, self.issue, self.anchor)
        self.assertEqual(result, "УСТРАНЕНО", explanation)


if __name__ == "__main__":
    unittest.main(verbosity=2)
