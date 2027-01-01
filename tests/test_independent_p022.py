"""Независимые регрессионные тесты Claude ПТО P0.2.2.

Скопировать файл в tests/ проекта и запустить:
  python -I -B -c "import sys,unittest;sys.path.insert(0,'.');r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('PTO_P022_Independent_Tests'));sys.exit(not r.wasSuccessful())"
из папки tests. На исходном P0.2.2 ожидаются два FAIL и один OK.
Все данные синтетические.
"""
import copy
from test_p02_2_norms import NormBase, synth_registry


class TestNormativeEvidenceAudit(NormBase):
    def test_N01_partial_substring_not_accepted_as_complete_clause(self):
        self.add_source()
        registry = synth_registry()
        # В файле полная фраза, но в реестр попадают только несколько слов.
        registry['clauses'][0]['versions'][0]['text'] = 'Синтетический текст пункта'
        self.load(registry)
        outcome = self.level('5', ['15.02.2026'])
        self.assertLess(outcome['B'], 2,
                        'Нельзя подтверждать полный пункт по подстроке: в ней могут отсутствовать условия и исключения')

    def test_N02_unverified_document_requisites_cannot_yield_B3(self):
        self.add_source()
        registry = synth_registry()
        registry['documents'][0]['requisites_status'] = 'не_сверены'
        self.load(registry)
        self.confirm('5', ['15.02.2026'])
        outcome = self.level('5', ['15.02.2026'])
        self.assertLess(outcome['B'], 3,
                        'Применимость не может превратить непроверенную идентичность документа в B3')

    def test_positive_verified_full_clause_still_reaches_B3(self):
        self.ready()
        self.confirm('5', ['15.02.2026'])
        self.assertEqual(self.level('5', ['15.02.2026'])['B'], 3)
