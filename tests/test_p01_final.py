"""Регрессионные тесты P0.1-final: закрытие вопроса Q_RD_CHANGE (tests/test_independent_fix4.py — файл аудитора
без изменений). Все данные синтетические."""
import json, unittest
import helpers as H
from pto_core import resolution as R, findings as FI, intake as I, basis as B


class QRdChange(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)
        self.iss = self.c.issues(rule="Q_RD_CHANGE", lineage="АОСР-2")[0]
        self.anchor = json.loads(self.iss["anchor_json"])

    def tearDown(self):
        self.c.close()

    def add_item(self, no, decision, in_rd):
        with self.c.s.tx("t", "тест"):
            B.add_approval(self.c.s, {"key": "A-" + no, "number_raw": "синт-" + no, "date": "01.11.2026",
                                      "items": [{"item_no": no, "subject": "лоток_фасад", "attribute": "артикул",
                                                 "decision": decision, "value_raw": "35103", "in_rd": in_rd}]})

    def silent(self):
        with self.c.s.tx("t", "тест"):
            rid = I.new_run(self.c.s, "crosscheck", "тест", {}, {})
        FI.process(self.c.s, rid, [], {"rules": ["Q_RD_CHANGE"], "lineages": self.anchor["lineages"]}, "тест")
        return self.c.s.get("issue", self.iss["id"])["status"]

    def test_only_refused_items_needs_recheck_status(self):
        with self.c.s.tx("t", "тест"):
            for ai in self.c.s.q("SELECT id FROM approval_item"):
                self.c.s.update("approval_item", ai["id"], {"decision": "отказано", "in_rd": "да"})
        v, why = R.verify(self.c.s, self.iss, self.anchor)
        self.assertEqual(v, "НЕ_ДОКАЗАНО", why)
        self.assertEqual(self.silent(), "требует_повторной_проверки")

    def test_postponed_and_unknown_are_not_approvals(self):
        with self.c.s.tx("t", "тест"):
            for ai in self.c.s.q("SELECT id FROM approval_item"):
                self.c.s.update("approval_item", ai["id"], {"decision": "отложено", "in_rd": "да"})
        self.add_item("9", "неизвестно", "да")
        self.assertEqual(R.verify(self.c.s, self.iss, self.anchor)[0], "НЕ_ДОКАЗАНО")

    def test_all_approved_items_must_be_in_rd(self):
        self.add_item("2", "согласовано", "да")
        v, why = R.verify(self.c.s, self.iss, self.anchor)  # исходный пункт 1.2: in_rd = неизвестно
        self.assertEqual(v, "СОХРАНЯЕТСЯ")
        self.assertIn("1.2", why)
        self.assertEqual(self.silent(), "открыто")
        with self.c.s.tx("t", "тест"):
            for ai in self.c.s.q("SELECT id FROM approval_item"):
                self.c.s.update("approval_item", ai["id"], {"in_rd": "да"})
        self.assertEqual(R.verify(self.c.s, self.iss, self.anchor)[0], "УСТРАНЕНО")
        self.assertEqual(self.silent(), "не_воспроизводится")

    def test_refused_item_does_not_block_approved_and_documented(self):
        with self.c.s.tx("t", "тест"):
            for ai in self.c.s.q("SELECT id FROM approval_item"):
                self.c.s.update("approval_item", ai["id"], {"in_rd": "да"})
        self.add_item("3", "отказано", "нет")
        self.assertEqual(R.verify(self.c.s, self.iss, self.anchor)[0], "УСТРАНЕНО")

    def test_no_items_at_all(self):
        with self.c.s.tx("t", "тест"):
            for ai in self.c.s.q("SELECT id FROM approval_item"):
                self.c.s.update("approval_item", ai["id"], {"attribute": "другое"})
        self.assertEqual(R.verify(self.c.s, self.iss, self.anchor)[0], "НЕ_ДОКАЗАНО")


if __name__ == "__main__":
    unittest.main()
