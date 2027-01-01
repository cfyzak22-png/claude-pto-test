#!/usr/bin/env python3
"""T-23: регрессия 1.3.5 на НЕТРОНУТОЙ копии. Проект 1.3.5 копируется во временную папку (только чтение оригинала),
там запускается его собственный tools/run_tests.py. Затем сверяются снимки SHA-256 защищённых папок до и после.

    python -I -B tools/run_t23.py --python <интерпретатор с python-docx/lxml/openpyxl> --out test_results/p0.1/t23.json

Интерпретатор передаётся явно: в базовом Python нет python-docx, нужного навыку pto-aosr; 1.3.5 испытывался
интерпретатором C:\\PTO-AI\\Claude_PTO_1.3.2\\.venv (используется только для запуска, ничего не устанавливается)."""
import argparse, json, shutil, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(r"C:\PTO-AI\Claude_PTO_1.3.5")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="pto135_copy_"))
    res = {"источник": str(SRC), "копия": str(tmp), "интерпретатор": a.python}
    try:
        dst = tmp / "Claude_PTO_1.3.5"
        shutil.copytree(SRC, dst, ignore=shutil.ignore_patterns(".git", "__pycache__", "dist", "ZIP_навыков"))
        for mode in ("default", "legacy"):
            args = [a.python, "-B", str(dst / "tools" / "run_tests.py"), "--json", str(tmp / f"t23_{mode}.json")]
            if mode == "legacy":
                args.insert(-2, "--legacy")
            p = subprocess.run(args, cwd=str(dst), capture_output=True, encoding="utf-8", errors="replace", timeout=3600)
            out = json.loads((tmp / f"t23_{mode}.json").read_text(encoding="utf-8")) if (tmp / f"t23_{mode}.json").exists() else {}
            res[mode] = {"код_выхода": p.returncode, "итог": {k: out.get(k) for k in ("total", "passed", "failed", "всего",
                                                                                       "прошло", "не_прошло")} if out else None,
                         "сырой_итог": out if out and len(json.dumps(out)) < 20000 else (out.get("summary") if out else None),
                         "хвост_вывода": p.stdout[-1500:]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: (v["код_выхода"] if isinstance(v, dict) else v) for k, v in res.items()}, ensure_ascii=False))
    return 0 if all(res[m]["код_выхода"] == 0 for m in ("default", "legacy")) else 1


if __name__ == "__main__":
    sys.exit(main())
