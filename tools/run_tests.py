#!/usr/bin/env python3
"""Запуск тестов P0.1, P0.2.1 и P0.2.2. Код выхода 0 только если всё прошло.

    python -I -B tools/run_tests.py [--legacy] [--json путь]

--legacy — дочерний процесс в режиме кодировки Windows по умолчанию (PYTHONUTF8=0, PYTHONIOENCODING не задан),
как у Python 3.12–3.14 на Windows без UTF-8 режима."""
import argparse, json, os, platform, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--legacy", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    env = dict(os.environ)
    if a.legacy:
        env["PYTHONUTF8"] = "0"
        env.pop("PYTHONIOENCODING", None)
    else:
        env["PYTHONIOENCODING"] = "utf-8"
    code = ("import sys,unittest; sys.path.insert(0,'.'); "
            "r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames("
            "['test_p01','test_audit_regressions','test_p01_fix','test_p01_fix_independent2','test_p01_fix2','test_independent_fix3','test_p01_fix3','test_independent_fix4','test_p01_final','test_p02_1','test_p02_2_f2','test_p02_2_norms','test_p02_2_fix','test_independent_p022','test_p02_2n_base','test_p02_3_matrix','test_p02_3_ocr','test_p02_3_independent','test_new_edges_audit','test_p023b_independent_additional','test_independent_p023c_new','test_p023d_freeze_review','test_p02_4_freeze','test_p02_4_pilot','test_p02_4_mutation_gaps'])); "
            "sys.exit(0 if r.wasSuccessful() else 1)")
    p = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=str(ROOT / "tests"), capture_output=True,
                       env=env, timeout=1800)
    err = p.stderr.decode("utf-8", errors="replace").replace("\r\n", "\n")
    tests = re.findall(r"^(\w+) \((test_\w+\.\w+)\.\w+\)(?:\n[^\n]*?)? \.\.\. (ok|FAIL|ERROR)$", err, re.M)
    m = re.search(r"^Ran (\d+) tests?", err, re.M)
    res = {"режим": "legacy (PYTHONUTF8=0)" if a.legacy else "utf-8", "python": sys.version.split()[0],
           "платформа": platform.platform(), "тестов": int(m.group(1)) if m else 0,
           "прошло": sum(1 for t in tests if t[2] == "ok"), "не_прошло": [f"{t[1]}.{t[0]}: {t[2]}" for t in tests if t[2] != "ok"],
           "код_выхода": p.returncode, "по_тестам": [{"класс": t[1], "тест": t[0], "итог": t[2]} for t in tests]}
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "по_тестам"}, ensure_ascii=False, indent=1))
    if p.returncode:
        print(err[-6000:], file=sys.stderr)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main())
