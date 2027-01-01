"""Два дополнительных пограничных теста независимого аудитора P0.2.3a.
Тестовые данные только синтетические. Оба сценария предназначены для предотвращения ложного снятия обязательности.
"""
import copy
import unittest
import test_p02_3_matrix as BASE
from pto_core import matrix as MX, findings as FI

class NewIndependentEdges(BASE.Base):
    def test_explicit_negative_does_not_silently_cancel_B3_requirement(self):
        self.ready()
        before = self.m()['АОСР|W-ТР']
        self.assertEqual(before['requirement'], 'требуется')
        self.assertEqual(before['basis']['B'], 3)
        self.tx(MX.add_req_source, {
            'key': 'SRC-NEG-B3', 'kind': 'перечень_ИД',
            'lineage_key': 'ПЕРЕЧЕНЬ-ИД', 'ref': 'Перечень ИД заказчика, синт.',
            'approved_by': 'заказчик синт.', 'approved_date': '01.04.2026', 'complete': True,
            'items': [{'doc_kind': 'АОСР', 'target': 'W-ТР', 'required': False,
                       'note': 'ошибочно исключён акт на скрываемую работу'}],
        })
        after = self.m()['АОСР|W-ТР']
        self.assertEqual(after['requirement'], 'требуется_выяснить',
                         f"Конфликт нормы B3 и отрицательного перечня не должен молча создавать 'не требуется': {after['requirement']}; {after['disputes']}")

    def test_unproven_requirement_after_profile_change_is_not_proven_resolution(self):
        self.ready()
        before = self.m()['АОСР|W-ТР']
        self.assertEqual(before['requirement'], 'требуется')
        self.tx(MX.set_presence, {'row': 'АОСР|W-ТР', 'status': 'подтверждено_отсутствие',
                                  'ref': 'Письмо-синт.', 'reason': 'подрядчик подтверждает, что акта нет'})
        self.assertEqual(self.m()['АОСР|W-ТР']['presence']['status'], 'подтверждено_отсутствие')
        p = copy.deepcopy(BASE.PROFILE)
        p['version'] += '-исправлен'
        self.profile(p)
        current = self.m()['АОСР|W-ТР']
        self.assertEqual(current['requirement'], 'требуется_выяснить')
        verdict, why = MX.verify_absent(self.s, {'field': 'АОСР|W-ТР'})
        self.assertEqual(verdict, 'НЕ_ДОКАЗАНО',
                         f"Нельзя считать акт появившимся/нарушение устранённым при потере подтверждения требуемости: {verdict}; {why}")

    def test_unproven_requirement_does_not_close_existing_issue_end_to_end(self):
        self.ready()
        self.tx(MX.set_presence, {'row': 'АОСР|W-ТР', 'status': 'подтверждено_отсутствие',
                                  'ref': 'Письмо-синт.', 'reason': 'акта нет'})
        old = self.run_issues()['АОСР|W-ТР']
        self.assertEqual(old['status'], 'открыто')
        p = copy.deepcopy(BASE.PROFILE)
        p['version'] += '-исправлен'
        self.profile(p)
        self.assertEqual(self.m()['АОСР|W-ТР']['requirement'], 'требуется_выяснить')
        rid, props = MX.run(self.s)
        FI.process(self.s, rid, props, {'rules': [MX.RULE], 'lineages': []})
        new = self.s.get('issue', old['id'])
        self.assertEqual(new['status'], 'требует_повторной_проверки',
                         f"Исходный акт отсутствует, но при потере B3 замечание закрыто: {new['status']}")

if __name__ == '__main__':
    unittest.main(verbosity=2)
