#!/usr/bin/env python3
"""Визуальная сверка критических нормативных пунктов с официальной публикацией (подготовка для инженера).

Запуск — в отдельном окружении (нужен Pillow):
    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/norm_visual_check.py \\
        --pages C:\\PTO-AI\\Claude_PTO_1.4_norm_sources_tmp\\ocrcmp --raw test_results/p0.2.3/ocr/raw \\
        --out test_results/p0.2.3/visual --list profiles/basis/visual_check_p0.2.3.json

Критический пункт — содержит отрицание, исключение, условие, модальность или числа (кроме номера пункта), либо при
сверке P0.2.2n имел расхождение. Для каждого: вырезка официального скана (место — по словам Tesseract best,
выравнивание с проверенным текстом), чтения критических слов двумя OCR и отметка расхождений OCR. Статус каждой
записи — «не_проверено»: отметку «сверено визуально» ставит инженер; уровень основания B этим инструментом НЕ
меняется (сходство OCR не повышает B)."""
import argparse, hashlib, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ocr_compare as OC  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

PAGEIDX = {1: 0, 2: 1, 3: 2, 4: 3, 27: 4, 28: 5, 29: 6}


def words_of(pages, ids):
    out = []
    for i in ids:
        ws = sorted(pages[i]["words"], key=lambda w: (w["l"], w["x"]))
        out += [(i, w) for w in ws if OC._word(w["t"])]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--list", required=True)
    a = ap.parse_args()
    raw, out = Path(a.raw), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    eng = {s: {e: OC.load(raw, s, e) for e in ("win", "tess_best")} for s in ("off344", "off369")}
    cc = {(r["part"], r["no"]): r for r in json.loads((ROOT / "profiles/basis/crosscheck_344.json").read_text(encoding="utf-8"))
          if "369" not in r["label"]}
    items = []
    for k, g in enumerate(OC.official_gt()):
        G_raw = [w for w in g["text"].split() if OC._word(w)]
        G = [OC.nt(w) for w in G_raw]
        crit = [i for i, w in enumerate(G_raw) if OC.cat(w) == "юридическое" or (OC.cat(w) == "число_дата" and i > 0)]
        prev = cc.get(tuple(g["ref"].split(" ", 1)[1].replace(" п. ", "|").split("|"))) if g["set"] == "off344" else None
        if not crit and not (prev and prev["status"] != "сверено"):
            continue
        idx = [PAGEIDX[p] if g["set"] == "off344" else p - 1 for p in g["pages"]]
        reads = {}
        for e in ("win", "tess_best"):
            T = words_of(eng[g["set"]][e], idx)
            pairs, _, _, _ = OC.semiglobal(G, [OC.nt(w["t"]) for _, w in T])
            reads[e] = {gi: (T[tj] if tj is not None else None) for gi, tj in pairs}
        boxes = {}
        for gi, hit in reads["tess_best"].items():
            if hit:
                boxes.setdefault(hit[0], []).append(hit[1])
        crops = []
        for pi, ws in sorted(boxes.items()):
            src = eng[g["set"]]["tess_best"][pi]["file"]
            img = Image.open(src).convert("RGB")
            x1 = max(0, min(w["x"] for w in ws) - 30)
            y1 = max(0, min(w["y"] for w in ws) - 30)
            x2 = min(img.width, max(w["x"] + w["w"] for w in ws) + 30)
            y2 = min(img.height, max(w["y"] + w["h"] for w in ws) + 30)
            crop = img.crop((x1, y1, x2, y2))
            d = ImageDraw.Draw(crop)
            for gi in crit:
                hit = reads["tess_best"].get(gi)
                if hit and hit[0] == pi:
                    w = hit[1]
                    d.rectangle([w["x"] - x1 - 3, w["y"] - y1 - 3, w["x"] + w["w"] - x1 + 3, w["y"] + w["h"] - y1 + 3],
                                outline=(220, 0, 0), width=3)
            name = f"{k:02d}_{g['ref'].replace('/', '').replace(' ', '_').replace('«', '').replace('»', '').replace(',', '').replace(':', '')}_стр{([1, 2, 3, 4, 27, 28, 29][pi] if g['set'] == 'off344' else pi + 1)}.png"
            crop.save(out / name)
            crops.append({"файл": name, "страница_файла": OC.file_name(src), "sha256": hashlib.sha256((out / name).read_bytes()).hexdigest()})
        tok = []
        for gi in crit:
            r = {e: (OC.nt(reads[e][gi][1]["t"]) if reads[e].get(gi) else "∅") for e in reads}
            tok.append({"слово": G_raw[gi], "категория": OC.cat(G_raw[gi]), "Windows": r["win"], "Tesseract_best": r["tess_best"],
                        "OCR_расходятся": r["win"] != r["tess_best"], "совпадает_с_текстом": r["tess_best"] == G[gi] and r["win"] == G[gi]})
        items.append({"пункт": g["ref"], "сверка_P0.2.2n": prev["status"] if prev else g["status"], "вырезки": crops,
                      "критические_слова": tok,
                      "нужно_внимание": [t["слово"] for t in tok if not t["совпадает_с_текстом"]],
                      "статус": "не_проверено", "проверил": "", "дата": ""})
    res = {"назначение": "визуальная сверка критических пунктов с официальной публикацией; отметку ставит инженер; "
                         "уровень B не меняется", "пунктов": len(items), "записи": items}
    Path(a.list).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"пунктов": len(items), "вырезок": sum(len(i["вырезки"]) for i in items),
                      "с_расхождением_OCR": [i["пункт"] for i in items if i["нужно_внимание"]]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
