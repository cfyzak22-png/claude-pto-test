#!/usr/bin/env python3
"""P1-MVP.4.1 (аудит E01): все тесты P1 при недоступной модели OCR best (как на машине аудитора): _best_dirs подменяется несуществующим
каталогом в этом же процессе. Тесты не изменяются.

    C:/PTO-AI/Claude_PTO_1.4_env/Scripts/python.exe -I -B tools/run_tests_p1_nobest.py"""
import re, sys, unittest
from pathlib import Path
from unittest.mock import patch
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
sys.path[:0] = [str(root / "tests"), str(root)]
src = (root / "tools" / "run_tests_p1.py").read_text(encoding="utf-8")
mods = eval(re.search(r"MODULES = (\[.*?\])", src).group(1))
import os
os.chdir(root / "tests")
with patch("pto_reader.pages._best_dirs", return_value=[Path("Z:/нет/tessdata_best")]):
    from pto_reader.pages import ocr_choice
    print("OCR:", ocr_choice()["модели"], "|", ocr_choice()["причина"])
    r = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(mods))
print("RESULT", r.testsRun, len(r.failures) + len(r.errors), len(r.skipped))
sys.exit(0 if r.wasSuccessful() else 1)
