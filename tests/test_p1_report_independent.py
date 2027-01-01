"""Адресные отрицательные сценарии к P1-MVP.2: представление отчёта, а не нормативная логика.
Запуск из корня проекта: PYTHONPATH=. python /path/to/test_report_independent.py
"""
import unittest
from pto_reader.report import build_groups


def s(role, lineage, value, *, field='марка', file='s.pdf', check=False):
    return {'роль_код': role, 'документ': lineage, 'значение':value, 'поле':field,
            'файл':file, 'зона':'с.1 стр.2 | '+field, 'стр_файла':1,
            'цитата':value, 'требует_сверки':check}


def issue(uid, rule, clazz, sources, ctx=(), aud='подрядчик'):
    return {'ID':uid, 'правило':rule, 'класс':clazz, 'аудитория':aud,
            'источники':sources, 'контекст':list(ctx), 'заголовок':'', 'действие':'', 'вопрос':''}


class IndependentReportScenarios(unittest.TestCase):
    def test_positive_same_line_in_act_and_schema_groups_once(self):
        rd='РД ЭОМ-А [project-a.pdf с.1]'
        i1=issue('X-1','XD_MARK_RD','РАСХОЖДЕНИЕ',[
            s('id_mark','АОСР № 3 [object-a.pdf с.1]','ЛСЭ-300'),
            s('rd_mark',rd,'ЛСЭ-400',file='project-a.pdf')])
        i2=issue('X-2','XD_MARK_RD','РАСХОЖДЕНИЕ',[
            s('id_mark','ИС № 1 [object-a.pdf с.2]','ЛСЭ-300'),
            s('rd_mark',rd,'ЛСЭ-400',file='project-a.pdf')])
        out=build_groups([i1,i2]); self.assertEqual(len(out),1)
        self.assertEqual(set(out[0]['ID']),{'X-1','X-2'})

    def test_distinct_projects_same_marks_must_not_be_merged(self):
        # Разные разделы ЭОМ и разные работы, случайно одинаковые обозначения.
        i1=issue('X-1','XD_MARK_RD','РАСХОЖДЕНИЕ',[
            s('id_mark','АОСР № 3 (участок А) [object-a.pdf с.1]','ЛСЭ-300',file='object-a.pdf'),
            s('rd_mark','РД 01-ЭОМ [project-a.pdf с.1]','ЛСЭ-400',file='project-a.pdf')])
        i2=issue('X-2','XD_MARK_RD','РАСХОЖДЕНИЕ',[
            s('id_mark','АОСР № 15 (участок Б) [object-b.pdf с.1]','ЛСЭ-300',file='object-b.pdf'),
            s('rd_mark','РД 02-ЭОМ [project-b.pdf с.1]','ЛСЭ-400',file='project-b.pdf')])
        out=build_groups([i1,i2]); self.assertEqual(len(out),2,
            'Ошибочно объединены два независимых участка/проекта в одну правку')

    def test_unrelated_certificate_cover_not_absorbed_by_mark(self):
        # Два разных проекта. Сертификат по Б не должен исчезать внутри замечания по А.
        mark=issue('X-1','XD_MARK_RD','РАСХОЖДЕНИЕ',[
            s('id_mark','АОСР № 3 [object-a.pdf с.1]','ЛСЭ-300',file='object-a.pdf'),
            s('rd_mark','РД 01-ЭОМ [project-a.pdf с.1]','ЛСЭ-400',file='project-a.pdf')])
        cover=issue('X-2','XD_QD_COVER','ВОПРОС',[
            s('mark','РД 02-ЭОМ [project-b.pdf с.1]','ЛСЭ-400',file='project-b.pdf')])
        out=build_groups([mark,cover]); self.assertEqual(len(out),2,
            'Вопрос по сертификату другого проекта ошибочно поглощён маркой первого')

    def test_ocr_only_mark_is_not_called_confirmed(self):
        # Защита от ошибочного статуса на уровне отчёта при неопределённом чтении.
        x=issue('X-1','XD_MARK_RD','РАСХОЖДЕНИЕ',[
            s('id_mark','АОСР № 4 [scan.pdf с.1]','ЛСЭ-300',file='scan.pdf',check=True),
            s('rd_mark','РД 01-ЭОМ [project.pdf с.1]','ЛСЭ-400',file='project.pdf')])
        out=build_groups([x]); self.assertNotEqual(out[0]['статус'],'Подтверждено',
            'В основе единственного расхождения OCR, требующий ручной проверки')

if __name__=='__main__': unittest.main(verbosity=2)
