#!/usr/bin/env python3
"""Фикстура базы прежней схемы для испытания миграции: создаётся КОДОМ ТЕГА (p0.1-final — схема 3, p0.2.1 — схема 4) (git archive во временную
папку), а не текущим кодом. Сценарий — синтетический контрольный комплект P0.1 с повторным чтением, Review,
Decision и объединением замечаний, чтобы миграция проверялась на прежних решениях.

    python -I -B tools/make_v3_fixture.py --out tests/data/v3_проверка

Результат: pto.db, anchors.log, export_v3.json (выгрузка замечаний кодом p0.1-final), fixture.json (тег, коммит,
SHA-256 файлов). Исходные данные проекта, 1.3.5 и Skills не затрагиваются."""
import argparse, hashlib, io, json, shutil, subprocess, sys, tarfile, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAG = "p0.1-final"  # по умолчанию; --tag p0.2.1 — база схемы 4

SCENARIO = r'''
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, ".")
import helpers as H
from pto_core import findings as FI, export as E
out = Path(sys.argv[1])
c = H.Case()
try:
    c.full(second_reading=True)
    s = c.s
    lse = c.issues(rule="CROSS_RD", lineage="АОСР-4", attribute="марка")[0]["id"]
    FI.review(s, lse, "критик", "НЕ_ОПРОВЕРГНУТО", "РД лист 7 и ИС совпадают, акт отличается")
    FI.decide(s, lse, "инженер", "ПОДТВЕРЖДЕНО", "сверено с оригиналом", "01.11.2026")
    pvc = [i["id"] for i in c.issues(rule="CROSS_QD", attribute="материал")]
    if len(pvc) >= 2:
        FI.merge(s, pvc[0], pvc[1], "инженер", "одна ошибка материала гофротрубы")
    if (Path("..") / "tools" / "load_norm_base.py").exists():   # с тега p0.2.2n — настоящая нормативная база
        sys.path.insert(0, str(Path("..") / "tools"))
        import load_norm_base as LB
        LB.load(s, "инженер")
    data = E.build(s)
    s.close()
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(c.case / "pto.db", out / "pto.db")
    shutil.copyfile(c.case / "anchors.log", out / "anchors.log")
    (out / "export_v3.json").write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
finally:
    shutil.rmtree(c.tmp, ignore_errors=True)
'''


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default=TAG)
    a = ap.parse_args()
    tag = a.tag
    out = (ROOT / a.out).resolve()
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-list", "-n", "1", tag], capture_output=True, text=True,
                            check=True).stdout.strip()
    arc = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", tag], capture_output=True, check=True).stdout
    tmp = Path(tempfile.mkdtemp(prefix="pto14_v3fx_"))
    try:
        with tarfile.open(fileobj=io.BytesIO(arc)) as t:
            t.extractall(tmp, filter="data")
        script = tmp / "_scenario.py"
        script.write_text(SCENARIO, encoding="utf-8")
        p = subprocess.run([sys.executable, "-I", "-B", str(script), str(out)], cwd=str(tmp / "tests"),
                           capture_output=True, encoding="utf-8", errors="replace")
        if p.returncode:
            print(p.stderr, file=sys.stderr)
            return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    info = {"тег": tag, "коммит": commit, "назначение": f"база, созданная кодом {tag}, для испытания миграции (синтетика)",
            "файлы": {f.name: sha(f) for f in sorted(out.iterdir()) if f.name != "fixture.json"}}
    (out / "fixture.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
