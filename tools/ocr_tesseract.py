#!/usr/bin/env python3
"""Распознавание PNG программой Tesseract 5 (только чтение изображений). Вывод — JSON того же вида, что у
tools/norm_ocr_windows.ps1: [{"file", "lines": [...], "words": [{t, l, x, y, w, h, conf}], "engine": {...}}],
поэтому результаты обоих OCR обрабатываются одними функциями (tools/norm_build.py: ocr_pages).

    python -I -B tools/ocr_tesseract.py --dir <папка PNG> --out <json> [--lang rus+eng] [--tessdata <папка>]
                                        [--psm 3] [--oem 1]

Программа: C:\\Program Files\\Tesseract-OCR\\tesseract.exe (или --exe). Модели по умолчанию — tessdata установки
(«fast»); --tessdata C:\\PTO-AI\\Claude_PTO_1.4_env\\tessdata_best — модели tessdata_best."""
import argparse, csv, hashlib, io, json, subprocess, sys, time
from pathlib import Path

EXE = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


def version(exe=EXE):
    p = subprocess.run([str(exe), "--version"], capture_output=True, encoding="utf-8", errors="replace")
    return (p.stdout or p.stderr).splitlines()[0].strip()


def langs(exe=EXE, tessdata=None):
    cmd = [str(exe), "--list-langs"] + (["--tessdata-dir", str(tessdata)] if tessdata else [])
    p = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    return [x.strip() for x in (p.stdout or "").splitlines()[1:] if x.strip()]


def recognize(img, lang="rus+eng", tessdata=None, psm=3, oem=1, exe=EXE):
    """-> {"file", "lines", "words", "seconds"} для одного изображения (TSV Tesseract)."""
    cmd = [str(exe), str(img), "stdout", "-l", lang, "--psm", str(psm), "--oem", str(oem)]
    if tessdata:
        cmd += ["--tessdata-dir", str(tessdata)]
    t0 = time.perf_counter()
    p = subprocess.run(cmd + ["tsv"], capture_output=True)
    dt = time.perf_counter() - t0
    if p.returncode:
        raise RuntimeError(f"tesseract {img}: {p.stderr.decode('utf-8', 'replace')[:300]}")
    rows = list(csv.DictReader(io.StringIO(p.stdout.decode("utf-8", "replace")), delimiter="\t", quoting=csv.QUOTE_NONE))
    words, lines, keys = [], [], {}
    for r in rows:
        if r.get("level") != "5" or not (r.get("text") or "").strip():
            continue
        k = (r["block_num"], r["par_num"], r["line_num"])
        if k not in keys:
            keys[k] = len(keys) + 1
            lines.append([])
        li = keys[k]
        words.append({"t": r["text"].strip(), "l": li, "x": int(r["left"]), "y": int(r["top"]), "w": int(r["width"]),
                      "h": int(r["height"]), "conf": round(float(r["conf"]), 1)})
        lines[li - 1].append(r["text"].strip())
    return {"file": str(img), "lines": [" ".join(x) for x in lines], "words": words, "seconds": round(dt, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", default="rus+eng")
    ap.add_argument("--tessdata", default=None)
    ap.add_argument("--psm", type=int, default=3)
    ap.add_argument("--oem", type=int, default=1)
    ap.add_argument("--exe", default=str(EXE))
    a = ap.parse_args()
    exe = Path(a.exe)
    eng = {"tool": "tesseract", "version": version(exe), "lang": a.lang, "psm": a.psm, "oem": a.oem,
           "tessdata": a.tessdata or "установка (fast)",
           "models_sha256": {l: hashlib.sha256((Path(a.tessdata or exe.parent / "tessdata") / f"{l}.traineddata")
                                               .read_bytes()).hexdigest() for l in a.lang.split("+")}}
    out = []
    for img in sorted(Path(a.dir).glob("*.png")):
        r = recognize(img, a.lang, a.tessdata, a.psm, a.oem, exe)
        r["input_sha256"] = hashlib.sha256(img.read_bytes()).hexdigest()
        r["engine"] = eng
        out.append(r)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"страниц": len(out), "слов": sum(len(r["words"]) for r in out),
                      "секунд": round(sum(r["seconds"] for r in out), 1), **{k: eng[k] for k in ("version", "lang", "tessdata")}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
