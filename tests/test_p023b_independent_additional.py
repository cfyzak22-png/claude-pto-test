"""Независимые тесты P0.2.3b (R03).

Положить в каталог tests/ распакованного Claude ПТО 1.4.
Запуск из tests/: python -B -m unittest -v test_p023b_independent_additional
"""
import unittest
import test_p02_3_matrix as T
from pto_core import matrix as MX
from pto_core.util import PtoError


class AdditionalMatrixAudit(T.Base):
    def _required_and_absent(self):
        attrs = [{"target": "W-ТР", "attr": a, "value": v,
                  "source_kind": "РД", "source_ref": "РД-ЭС"}
                 for a, v in (("скрываемость", "да"),
                              ("контроль_после_закрытия", "невозможен"))]
        r = self.ready(extra=attrs)["АОСР|W-ТР"]
        self.assertEqual(r["requirement"], "требуется")
        self.assertEqual(r["confidence"], "высокая")
        self.assertEqual(r["basis"]["B"], 3)
        self.tx(MX.set_presence, {"row": "АОСР|W-ТР", "status": "подтверждено_отсутствие",
                                  "ref": "ПИСЬМО-7", "reason": "подрядчик подтвердил, что акт не оформлялся"})
        self.assertEqual(self.run_issues()["АОСР|W-ТР"]["klass"], "НАРУШЕНИЕ")

    def test_R03_negative_engineer_decision_without_basis_must_not_cancel_B3(self):
        """Решение «не требуется» без ссылки не отменяет B3 и подтверждённое отсутствие."""
        self._required_and_absent()
        try:
            self.tx(MX.decide_row, {"row": "АОСР|W-ТР", "decision": "не_требуется",
                                    "reason": "Не нужен, считаю так"})
        except PtoError:
            return  # отказ в необоснованном решении приемлем
        r = self.m()["АОСР|W-ТР"]
        self.assertNotEqual((r["requirement"], r["confidence"]),
                            ("не_требуется", "высокая"),
                            "Необоснованное решение инженера без ссылки отменило обязательность B3")
        verdict, reason = MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})
        self.assertNotEqual(verdict, "УСТРАНЕНО", reason)

    def test_positive_real_AOSR_confirmed_by_engineer_resolves_absence(self):
        """Положительный контроль: позднее подтверждение соответствующего АОСР устраняет вопрос."""
        self._required_and_absent()
        self.tx(MX.set_presence, {"row": "АОСР|W-ТР", "status": "предоставлен",
                                  "lineage_key": "АОСР-1", "link_basis": "инженер"})
        self.assertEqual(MX.verify_absent(self.s, {"field": "АОСР|W-ТР"})[0], "УСТРАНЕНО")


if __name__ == "__main__":
    unittest.main()
