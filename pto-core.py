#!/usr/bin/env python3
"""Запуск: py -I -B pto-core.py <команда> ... (только стандартная библиотека Python 3.12+)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pto_core.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
