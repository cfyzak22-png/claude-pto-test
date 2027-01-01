"""Independent regression for P1-MVP.2 report grouping / approval context.
Run from extracted project root:
  PYTHONPATH=. python /path/to/test_p1_report_decisions_independent.py
This script DOES NOT change the product code.
"""
import unittest
from pto_reader.report import build_groups


def ev(role, document, value, field='марка', file='file.pdf', check=False):
    return {'роль_код':role, 'документ':document, 'значение':value,
            'поле':field, 'файл':file, 'зона':'с.1 стр.2 | '+field,
            'стр_файла':1, 'цитата':value, 'требует_сверки':check}


def mark_issue(ident, kind, decision):
    # Two independent works linked to one common project requirement.
    project='РД 55-26-ЭС [rd.pdf с.2]'
    sources=[ev('id_mark', f'АОСР № {ident} [{ident}.pdf с.1]', 'ЛСЭ-300',
                field='п3.материал2.марка', file=f'{ident}.pdf'),
             ev('rd_mark', project, 'ЛСЭ-400',
                field='лента1.марка', file='rd.pdf')]
    context=[ev('контекст', f'Письмо [{ident}-letter.pdf с.1]',decision,
                field='решение2.решение',file=f'{ident}-letter.pdf')]
    return {'ID':ident,'правило':'XD_MARK_RD','класс':'РАСХОЖДЕНИЕ',
            'аудитория':'подрядчик','источники':sources,'контекст':context,
            'заголовок':'','действие':'','вопрос':''}


class DecisionGroupingAudit(unittest.TestCase):
    def test_positive_same_decision_can_be_grouped(self):
        groups=build_groups([mark_issue('1','lineA','согласована'),
                             mark_issue('9','lineB','согласована')])
        self.assertEqual(len(groups),1)
        self.assertEqual(set(groups[0]['ID']),{'1','9'})

    def test_conflicting_decisions_must_not_be_erased(self):
        groups=build_groups([mark_issue('1','lineA','согласована'),
                             mark_issue('9','lineB','не согласована')])
        all_ids=[i for g in groups for i in g['ID']]
        self.assertEqual(set(all_ids),{'1','9'})
        if len(groups)==1:
            # A single question is acceptable only if the conflict is explicit and no
            # unconditional confirmation is shown to a contractor.
            group=groups[0]
            text=group['суть'] + ' ' + group.get('что_сделать','')
            self.assertIn('согласована',text)
            self.assertIn('не согласована',text,
                          'Independent refusal must not disappear behind approval')
            self.assertEqual(group['статус'],'Требует уточнения',
                             'Contradictory approval evidence cannot yield confirmed status')
        else:
            # Separate work-specific points are also valid.
            self.assertEqual(len(groups),2)
            summaries='\n'.join(g['суть'] for g in groups)
            self.assertIn('согласована',summaries)
            self.assertIn('не согласована',summaries)

if __name__=='__main__':
    unittest.main(verbosity=2)
