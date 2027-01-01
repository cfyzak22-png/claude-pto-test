"""Независимые регрессионные тесты Claude ПТО 1.4 P0.2.3.

Разместить в каталоге tests/ исходного проекта 1.4 и запустить:
    py -I -B -m unittest -v test_p02_3_independent
(из каталога tests, при наличии зависимостей/путей проекта, как в остальных тестах).

Исходный P0.2.3: 4 FAIL + 1 OK; после исправлений ожидается 5 OK.
Не изменять исходные тесты ради этих сценариев.
"""
import unittest
import test_p02_3_matrix as BASE
from pto_core import matrix as MX
from pto_core.util import PtoError


class IndependentMatrixAudit(BASE.Base):
    def test_M01_wrong_document_type_must_not_cover_required_AOSR(self):
        """РД не становится АОСР от ручной привязки к строке АОСР."""
        self.ready()
        row = 'АОСР|W-ТР'
        p = {'row': row, 'status': 'предоставлен', 'lineage_key': 'РД-ЭС',
             'link_basis': 'инженер', 'ref': 'не тот тип документа'}
        try:
            self.tx(MX.set_presence, p)
        except PtoError:
            return  # корректный строгий отказ также приемлем
        pres = self.m()[row]['presence']
        self.assertNotEqual(pres['status'], 'предоставлен',
                            'Проект РД ошибочно засчитан за АОСР и погасил запрос')

    def test_M02_unverified_title_match_must_remain_a_question(self):
        """Предположительная связь по названию не закрывает проверку комплекта."""
        self.ready()
        row = 'АОСР|W-ТР'
        self.tx(MX.set_presence, {'row': row, 'status': 'предоставлен',
                                  'lineage_key': 'АОСР-1', 'link_basis': 'название'})
        r = self.m()[row]
        issues = self.run_issues()
        has_review_question = bool(issues.get(row)) or any(
            'связ' in q.lower() or 'провер' in q.lower() for q in r.get('questions', []))
        self.assertTrue(has_review_question,
                        'Связь АОСР с работой не подтверждена, но запрос проверки полностью исчез')

    def test_M02b_confirmed_absence_cannot_be_silenced_by_title_guess(self):
        """Предположение по названию не опровергает документированный ответ «акт не оформлен»."""
        self.ready()
        row = 'АОСР|W-ТР'
        self.tx(MX.set_presence, {'row': row, 'status': 'подтверждено_отсутствие',
                                  'ref': 'ПИСЬМО-7', 'reason': 'акт не оформлялся'})
        self.tx(MX.set_presence, {'row': row, 'status': 'предоставлен',
                                  'lineage_key': 'АОСР-1', 'link_basis': 'название'})
        r = self.m()[row]
        is_absent_or_disputed = (r['presence']['status'] == 'подтверждено_отсутствие'
                               or 'противореч' in r['presence'].get('reason', '').lower()
                               or any('связ' in q.lower() or 'противореч' in q.lower()
                                      for q in r.get('questions', [])))
        self.assertTrue(is_absent_or_disputed,
                        'Подтверждённое отсутствие скрыто одной неподтверждённой связью по названию')

    def test_M03_unrelated_F2_fact_cannot_confirm_work_conditions(self):
        """F2 о марке другого материала не доказывает скрываемость обратной засыпки."""
        self.ready()
        row = 'АОСР|W-ЗАС'
        self.assertEqual(self.m()[row]['requirement'], 'требуется_выяснить')
        self.c.load({
            'subjects': [{'key': 'другая_лента', 'kind': 'материал', 'name': 'Посторонняя лента'}],
            'text_blocks': [{'key': 'TB_X', 'doc': 'РД-ЭС', 'page': 1,
                             'zone': 'Z', 'field_path': 'п3.марка', 'text_raw': 'ЛСЭ-400',
                             'method': 'текстовый_слой', 'flags': ['ВИДИМОСТЬ_ПРОВЕРЕНА']}],
            'evidence': [{'key': 'EV_X', 'doc': 'РД-ЭС', 'page': 1, 'zone': 'Z',
                          'field_path': 'п3.марка', 'quote_raw': 'ЛСЭ-400',
                          'method': 'текстовый_слой', 'text_block': 'TB_X'}],
            'facts': [{'key': 'F_X', 'doc': 'РД-ЭС', 'subject': 'другая_лента',
                       'attribute': 'марка', 'value_raw': 'ЛСЭ-400', 'evidence': ['EV_X'],
                       'field_path': 'п3.марка', 'link_level': 2, 'link_basis': 'позиция'}],
        })
        fact = self.s.one("SELECT F FROM fact WHERE key='F_X'")
        self.assertEqual(fact['F'], 2, 'Положительный контроль: исходный посторонний факт действительно F2')
        for attr, value in [('скрываемость', 'да'),
                            ('контроль_после_закрытия', 'невозможен')]:
            self.tx(MX.set_attr, {'target': 'W-ЗАС', 'attr': attr, 'value': value,
                                  'source_kind': 'РД', 'source_ref': 'РД-ЭС',
                                  'fact': 'F_X'}, actor='агент')
        r = self.m()[row]
        self.assertFalse(r['requirement'] == 'требуется' and r['confidence'] == 'высокая',
                         'Посторонний факт F2 ошибочно подтвердил обе характеристики засыпки')

    def test_positive_same_type_confirmed_by_engineer(self):
        """Положительный контроль: действительный АОСР можно привязать к своей работе."""
        self.ready()
        row = 'АОСР|W-ТР'
        self.tx(MX.set_presence, {'row': row, 'status': 'предоставлен',
                                  'lineage_key': 'АОСР-1', 'link_basis': 'инженер'})
        self.assertEqual(self.m()[row]['presence']['status'], 'предоставлен')


if __name__ == '__main__':
    unittest.main()
