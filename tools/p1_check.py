#!/usr/bin/env python3
"""P1-MVP.2: проверка папки объекта одной командой (окружение читателя):

    C:\PTO-AI\Claude_PTO_1.4_env\Scripts\python.exe -I -B tools/p1_check.py --object <папка> --out <новая папка>

То же делает окно «Проверить_документы.bat». Промежуточные JSON пользователь не создаёт."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pto_reader.pipeline import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
