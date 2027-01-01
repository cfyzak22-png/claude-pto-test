"""Независимые контрольные тесты для Claude ПТО P1-MVP.3.

Скопировать в tests/ исходного дерева и запустить:
    python -m unittest tests/test_p1mvp3_independent.py -v
или (из папки tests):
    python -m unittest test_p1mvp3_independent -v

Ожидается на НЕисправленной P1-MVP.3: 1 OK, 3 FAIL.
Каждый тест создаёт/использует только временные копии; оригиналы не изменяются.
"""
import hashlib
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tests' / 'data' / 'p1_control' / 'object'
CELL = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def patch_formula_cache(src, dst):
    """Только в тестовой копии: формула E6 с вычисленным кэшем 118.4."""
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, 'w') as zo:
        for info in zi.infolist():
            raw = zi.read(info.filename)
            if info.filename == 'xl/worksheets/sheet1.xml':
                root = ET.fromstring(raw)
                c = next(c for c in root.iter(CELL + 'c') if c.get('r') == 'E6')
                for ch in list(c):
                    c.remove(ch)
                ET.SubElement(c, CELL + 'f').text = 'SUM(E3:E5)'
                ET.SubElement(c, CELL + 'v').text = '118.4'
                raw = ET.tostring(root, encoding='utf-8', xml_declaration=True)
            zo.writestr(info, raw)


def cached_value(path, address='E6'):
    with zipfile.ZipFile(path) as z:
        r = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
        c = next(c for c in r.iter(CELL + 'c') if c.get('r') == address)
        return c.findtext(CELL + 'f'), c.findtext(CELL + 'v')


def red_highlighted_texts(path, page_number):
    import pdfplumber
    from pypdf import PdfReader
    out = []
    reader = PdfReader(str(path))
    with pdfplumber.open(str(path)) as pdf:
        h = float(pdf.pages[page_number - 1].height)
        for a in reader.pages[page_number - 1].get('/Annots') or []:
            a = a.get_object()
            if a.get('/Subtype') != '/Highlight':
                continue
            col = [float(v) for v in a.get('/C', [])]
            if len(col) != 3 or not (col[0] > .9 and col[1] < .4 and col[2] < .4):
                continue
            r = [float(v) for v in a['/Rect']]
            box = (r[0] + .5, h - r[3] + .5, r[2] - .5, h - r[1] - .5)
            out.append((pdf.pages[page_number - 1].within_bbox(box).extract_text() or '').strip())
    return out


class ReviewIntegrityIndependent(unittest.TestCase):
    def test_xlsx_formula_cache_must_survive_comments(self):
        from pto_reader.review import review_xlsx, check_xlsx, ST_INTERNAL
        with tempfile.TemporaryDirectory(prefix='ind_p1mv3_') as tmp:
            t = Path(tmp)
            src = t / 'formula_cached.xlsx'
            dst = t / 'formula_cached_review.xlsx'
            patch_formula_cache(SOURCE / '03_Смета' / 'Смета_синт.xlsx', src)
            mark = {'место': {'зона_строки': 'лист «ЛСР 02-01-01», строка 5'},
                    'значение': '90', 'статус': ST_INTERNAL, 'комментарий': 'Проверить E5'}
            created, warnings = review_xlsx(src, dst, [mark])
            if not created:
                self.assertIn('формул', ' '.join(warnings + [mark.get('причина', '')]).lower(),
                              'Если книга отклонена ради безопасности, это нужно объяснить')
                return
            self.assertTrue(check_xlsx(src, dst)[0])
            self.assertEqual(cached_value(dst), cached_value(src),
                             'Рецензирование уничтожило ранее вычисленное значение формулы, но check_xlsx дало OK')

    def test_confirmed_red_not_on_correct_project_requirement(self):
        from pto_reader.pipeline import run
        with tempfile.TemporaryDirectory(prefix='ind_p1mv3_') as tmp:
            t = Path(tmp)
            inp, out = t / 'object', t / 'result'
            shutil.copytree(SOURCE, inp)
            r = run(inp, out)
            pdf = Path(r['рецензирование']['папка']) / '02_Проект' / 'РД_ЭС_синт_замечания.pdf'
            if not pdf.exists():  # Когда нет ошибок в самом проекте, его могут не рецензировать вовсе
                return
            red = red_highlighted_texts(pdf, 2)
            self.assertNotIn('ЛСЭ-400', red,
                             'Проектная марка ЛСЭ-400 верна; нельзя красным выделять её как ошибку подрядчика')

    def test_confirmed_red_not_on_aosr_number_without_proven_error(self):
        from pto_reader.pipeline import run
        with tempfile.TemporaryDirectory(prefix='ind_p1mv3_') as tmp:
            t = Path(tmp)
            inp, out = t / 'object', t / 'result'
            shutil.copytree(SOURCE, inp)
            r = run(inp, out)
            pdf = Path(r['рецензирование']['папка']) / '01_ИД' / 'Комплект_ИД_синт_замечания.pdf'
            red = red_highlighted_texts(pdf, 6)
            self.assertFalse(any(s.replace(' ', '') in ('3', '№3') for s in red),
                             'Номер акта №3 корректно прочитан, его ошибочность не доказана: красная подсветка вводит в заблуждение')

    def test_positive_pdf_incremental_original_bytes_unchanged(self):
        from pto_reader.pipeline import run
        with tempfile.TemporaryDirectory(prefix='ind_p1mv3_') as tmp:
            t = Path(tmp)
            inp, out = t / 'object', t / 'result'
            shutil.copytree(SOURCE, inp)
            original = inp / '01_ИД' / 'Комплект_ИД_синт.pdf'
            before = original.read_bytes()
            result = run(inp, out)
            output = Path(result['рецензирование']['папка']) / '01_ИД' / 'Комплект_ИД_синт_замечания.pdf'
            self.assertTrue(output.read_bytes().startswith(before))
            self.assertEqual(original.read_bytes(), before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
