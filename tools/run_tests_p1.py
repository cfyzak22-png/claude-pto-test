#!/usr/bin/env python3
"""Тесты P1-MVP (читатель документов) — в окружении читателя:

    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/run_tests_p1.py [--json путь]

Основной набор (tools/run_tests.py, stdlib) эти тесты пропускает: нужны pdfplumber, pypdfium2, openpyxl, python-docx
и Tesseract для сканов."""
import argparse, json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = ["test_p1_reader", "test_p1_mvp1_independent", "test_p1_mvp2", "test_p1_report", "test_p1_report_independent", "test_p1_report_conflicting_decisions", "test_p1_review", "test_p1_review_full", "test_p1mvp3_independent", "test_pilot1_reader_regressions", "test_p1_mvp4", "test_p1_mvp42"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    a = ap.parse_args()
    code = ("import sys,unittest; sys.path.insert(0,'.'); sys.path.insert(0,'..'); "
            "r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(" + repr(MODULES) + ")); "
            "print('RESULT', r.testsRun, len(r.failures)+len(r.errors), len(r.skipped)); sys.exit(0 if r.wasSuccessful() else 1)")
    p = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=str(ROOT / "tests"), capture_output=True,
                       encoding="utf-8", errors="replace")
    line = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
    n, bad, skipped = map(int, line[-1].split()[1:]) if line else (0, -1, 0)
    res = {"python": sys.version.split()[0], "тестов": n, "не_прошло": bad, "пропущено": skipped, "код_выхода": p.returncode}
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False))
    if p.returncode:
        print(p.stderr[-4000:], file=sys.stderr)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
