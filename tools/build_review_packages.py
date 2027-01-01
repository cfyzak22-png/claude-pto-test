#!/usr/bin/env python3
"""Пакеты независимой рецензии эталона P0.2.4: часть А (слепая) и часть Б (сверка) — отдельными архивами.

    py -I -B tools/build_review_packages.py --version 0.3 --out dist

Часть А содержит только инструкцию и бланк — ни эталона, ни выводов системы (проверяется перед записью: имена файлов
и содержимое). Часть Б выдаётся рецензенту после сдачи части А."""
import argparse, hashlib, json, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
E = ROOT / "etalon" / "p0.2.4"
FORBIDDEN_IN_A = ("etalon_", "checklist_B", "review_B", "ЗАКЛЮЧЕНИЕ", "ПОДТВЕРЖДЕНИЯ", "matrix", "mx_", "frozen")


def pack(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for arc, src in files:
            z.write(src, arc)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    v = a.version
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    A = [("README_A.md", E / "reviewer" / "README_A.md"), ("form_A_blind.json", E / "reviewer" / "form_A_blind.json")]
    for arc, src in A:
        text = src.read_text(encoding="utf-8")
        bad = [w for w in FORBIDDEN_IN_A if w in arc]
        if bad or "etalon_ЭОМ" in text or "\"строки\"" in text or "ИЗМЕРЯЕМЫЕ" in text:
            print(f"часть А: недопустимое содержимое в {arc}", file=sys.stderr)
            return 2
    B = [(f"etalon_ЭОМ_КЛ_v{v}.json", E / f"etalon_ЭОМ_КЛ_v{v}.json"),
         (f"review_B_template_v{v}.json", E / "reviewer" / f"B_v{v}" / f"review_B_template_v{v}.json"),
         ("README_B.md", E / "reviewer" / f"B_v{v}" / "README_B.md"),
         ("ПОДТВЕРЖДЕНИЯ_В1-В8.md", E / "reviewer" / f"B_v{v}" / "ПОДТВЕРЖДЕНИЯ_В1-В8.md"),
         (f"ЗАКЛЮЧЕНИЕ_ИНЖЕНЕРУ_v{v}.md", E / f"ЗАКЛЮЧЕНИЕ_ИНЖЕНЕРУ_v{v}.md"),
         (f"checklist_B_v{v}.csv", E / "reviewer" / f"checklist_B_v{v}.csv"),
         ("form_A_blind.json", E / "reviewer" / "form_A_blind.json")]
    tpl = json.loads(B[1][1].read_text(encoding="utf-8"))
    if tpl["эталон"]["sha256"] != hashlib.sha256(B[0][1].read_bytes()).hexdigest():
        print("бланк части Б относится к другой версии эталона", file=sys.stderr)
        return 2
    res = {"часть_А": {"файл": f"P0.2.4_рецензия_часть_А.zip", "sha256": pack(out / "P0.2.4_рецензия_часть_А.zip", A),
                       "состав": [x for x, _ in A]},
           "часть_Б": {"файл": f"P0.2.4_рецензия_часть_Б_v{v}.zip",
                       "sha256": pack(out / f"P0.2.4_рецензия_часть_Б_v{v}.zip", B), "состав": [x for x, _ in B]}}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
