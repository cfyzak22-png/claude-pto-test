#!/usr/bin/env python3
"""Запуск читателя P1-MVP (окружение с pdfplumber/pypdfium2/openpyxl/python-docx):

    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/p1_read.py --object <папка> --out <result.json>"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pto_reader.reader import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
