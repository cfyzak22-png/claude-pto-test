#!/usr/bin/env python3
"""Сборка ZIP для независимой проверки кода и проверка архива: распаковка в пустую временную папку,
сверка SHA-256 каждого файла с проектом и запуск всех тестов из распакованной копии. P0.2.1: имена с кириллицей —
флаг UTF-8 у каждого не-ASCII имени и распаковка tools/ziputil.safe_extract (с перекодировкой CP866 для архивов
без флага и отказом при выходе за папку).

    python -I -B tools/build_zip.py --out dist/Claude_PTO_1.4_P0.1.zip --report test_results/p0.1/zip_verify.json"""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ziputil  # noqa: E402
EXCLUDE_DIRS = {".git", "__pycache__", "dist"}
TOP = "Claude_PTO_1.4_P0.2.1"  # по умолчанию; задаётся --top


def files():
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = sorted(d for d in dn if d not in EXCLUDE_DIRS)
        for f in sorted(fn):
            p = Path(dp) / f
            if p.suffix != ".pyc":
                yield p


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    global TOP
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--top", default=TOP)
    a = ap.parse_args()
    TOP = a.top
    out = (ROOT / a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    report_rel = (ROOT / a.report).resolve().relative_to(ROOT).as_posix()
    listing = {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files():
            rel = p.relative_to(ROOT).as_posix()
            if rel == report_rel:
                continue  # отчёт о проверке архива пишется после упаковки
            z.write(p, f"{TOP}/{rel}")
            listing[rel] = sha(p)
    tmp = Path(tempfile.mkdtemp(prefix="pto14_zip_"))
    res = {"архив": str(out), "sha256_архива": sha(out), "файлов": len(listing)}
    try:
        with zipfile.ZipFile(out) as z:
            res["testzip"] = z.testzip()
            roots = {n.split("/")[0] for n in z.namelist()}
            res["один_корень"] = roots == {TOP}
        res["не_ascii_имён"] = sum(1 for r in listing if not r.isascii())
        res["имена_без_флага_utf8"] = ziputil.utf8_flags_ok(out)
        names = ziputil.safe_extract(out, tmp)
        res["имена_совпадают"] = sorted(n[len(TOP) + 1:] for n in names) == sorted(listing)
        base = tmp / TOP
        mism = [r for r, h in listing.items() if not (base / r).is_file() or sha(base / r) != h]
        res["файлы_совпадают_с_проектом"] = not mism
        res["расхождения"] = mism
        p = subprocess.run([sys.executable, "-I", "-B", str(base / "tools" / "run_tests.py")], cwd=str(base),
                           capture_output=True, encoding="utf-8", errors="replace", timeout=1800)
        summary = json.loads(p.stdout[:p.stdout.rfind("}") + 1]) if "{" in p.stdout else {}
        res["тесты_из_архива"] = {"код_выхода": p.returncode, "тестов": summary.get("тестов"),
                                  "прошло": summary.get("прошло"), "не_прошло": summary.get("не_прошло")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res["итог"] = bool(res["один_корень"] and res["testzip"] is None and res["файлы_совпадают_с_проектом"]
                       and res["имена_совпадают"] and not res["имена_без_флага_utf8"]
                       and res["тесты_из_архива"]["код_выхода"] == 0)
    Path(ROOT / a.report).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res["итог"] else 1


if __name__ == "__main__":
    sys.exit(main())
