# -*- coding: utf-8 -*-
"""Независимые регрессионные тесты Claude ПТО 1.4-R2.1 P0.1.

Положите файл в папку tests проекта. Запуск из корня проекта:
    py -B tests\test_audit_regressions.py

Тесты намеренно фиксируют желаемое поведение. В исходном архиве P0.1
они должны показать дефекты, а после исправления пройти.
Только синтетические данные; создание временных папок и их удаление.
"""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
# also work if file is outside project during independent audit
import helpers as H
import control_case as CC
from pto_core import findings as FI, gates as G, facts as F, scoring as S
from pto_core.util import PtoError


class IndependentDefectTests(unittest.TestCase):
    def setUp(self):
        self.c = H.Case()
        self.c.full(second_reading=True)

    def tearDown(self):
        self.c.close()

    def _submit(self, rule, factkeys, title, **kw):
        defaults = {'rule': rule, 'kind': 'discrepancy',
                    'docs': ['РД-ЛИСТ7', 'ИС-1'], 'field': 'марка',
                    'subject': 'лента_сигнальная', 'attribute': 'марка',
                    'facts': factkeys, 'conclusion': 'C2', 'priority': 'техническое',
                    'audience': 'подрядчик', 'title': title}
        defaults.update(kw)
        FI.submit_agent_proposals(self.c.s, [defaults], 'агент')
        return self.c.s.one('SELECT * FROM issue WHERE rule=?', (rule,))

    def test_01_equal_values_cannot_be_discrepancy(self):
        try:
            r = self._submit('AGENT_TEST_EQUAL', ['rd-lse', 'is-lse'], 'Одинаковые значения')
        except PtoError:
            return  # корректное отклонение ложного предложения
        self.assertTrue(r is None or r['klass'] != 'РАСХОЖДЕНИЕ', 'РАВНО нельзя считать расхождением')
        if r is not None:
            self.assertNotEqual(G.admit(self.c.s, r)[0], 1)

    def test_02_evidence_of_other_document_does_not_certify_fact(self):
        try:
            with self.c.s.tx('independent-test', 'инженер'):
                fid = F.add_fact(self.c.s, {
                'key': 'wrong-evidence-doc', 'doc': 'АОСР-1',
                'subject': 'лента_сигнальная', 'attribute': 'марка',
                'value_raw': 'ЛСЭ-400', 'evidence': ['ev-rd-lse'],
                'field_path': 'п3.материал', 'link_level': 2, 'link_basis': 'позиция'})
        except PtoError:
            return  # корректное отклонение доказательства от чужого документа
        self.assertLess(self.c.s.get('fact', fid)['F'], 2,
                        'Доказательство из РД не подтверждает чтение АОСР-1')

    def test_03_wrong_class_is_not_perfect_classification(self):
        export = {'замечания': [{'ID': 'Z1', 'статус': 'открыто', 'временный': False,
            'класс': 'НАРУШЕНИЕ', 'раздел_02': 1,
            'якорь': {'rule': 'X', 'lineages': ['A']},
            'причины_недопуска': [], 'причины_класса': []}]}
        gold = {'items': [{'id': 'G1', 'match': {'rule': 'X'},
            'label': 'ИСТИННАЯ_ОШИБКА', 'expected_class': 'РЕДАКЦИОННОЕ'}]}
        result = S.score(export, gold)
        # TP для правильного класса, а не только для совпадения якоря.
        self.assertNotEqual(result['сводка']['полнота_по_классам']['РЕДАКЦИОННОЕ'], 1.0,
                            'НАРУШЕНИЕ не является правильной классификацией редакционной ошибки')

    def test_04_weak_reading_cannot_close_issue(self):
        issue = self.c.issues(rule='CROSS_RD', lineage='АОСР-4', attribute='марка')[0]
        iid = issue['id']
        self.c.load({'documents': [{'lineage_key': 'АОСР-4', 'versions': [{
            'file': '03_ИД/Комплект_синт.pdf', 'page_from': 8, 'page_to': 9,
            'content_fp': 'newv_ocr_only'}]}],
            'evidence': [{'key': 'ocrnew', 'doc': 'АОСР-4', 'page': 1, 'zone': 'п3',
                          'quote_raw': 'ЛСЭ-400', 'method': 'ocr'}],
            'facts': [{'key': 'newocrfact', 'doc': 'АОСР-4',
                       'subject': 'лента_сигнальная', 'attribute': 'марка',
                       'value_raw': 'ЛСЭ-400', 'evidence': ['ocrnew'],
                       'field_path': 'п3.материал', 'link_level': 2, 'link_basis': 'позиция'}]})
        self.assertEqual(self.c.s.one('SELECT F FROM fact WHERE key=?', ('newocrfact',))['F'], 1)
        self.c.cross()
        self.assertNotEqual(self.c.s.get('issue', iid)['status'], 'устранено',
                            'Нельзя закрывать замечание после одного OCR-чтения')

    def test_05_agent_C2_without_review_must_not_confirm(self):
        try:
            r = self._submit('AGENT_TEST_UNREVIEWED', ['a4-lse', 'rd-lse'],
                'Разные значения, но независимый критик не проверял',
                docs=['АОСР-4', 'РД-ЛИСТ7'], field='п3.материал')
        except PtoError:
            return  # запрещено самостоятельно объявлять C2
        self.assertTrue(r is None or G.admit(self.c.s, r)[0] != 1,
                            'Уровень C2 не должен возникать только из JSON-предложения агента')


if __name__ == '__main__':
    unittest.main(verbosity=2)
