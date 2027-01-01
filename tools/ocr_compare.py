#!/usr/bin/env python3
"""Сравнение OCR (Windows.Media.Ocr, Tesseract fast, Tesseract best) на одинаковых контрольных страницах.

    python -I -B tools/ocr_compare.py --raw test_results/p0.2.3/ocr/raw --out test_results/p0.2.3/ocr/ocr_compare.json

Эталоны:
  * синтетические страницы (tests/data/ocr_control/gt.json) — точный текст и рамки слов; слово OCR относится к
    эталонному слову по положению (центр в рамке), поэтому оцениваются и таблица, и координаты;
  * официальные сканы 344/пр (стр. 1–4, 27–29) и 369/пр — проверенные тексты пунктов (profiles/basis/crosscheck_344.json,
    подпункты «в», «г» п. 5 — реестр P0.2.2n). Пункт выравнивается с потоком слов страниц полуглобальным выравниванием
    (пропуск соседнего текста бесплатен). ОГРАНИЧЕНИЕ: эти тексты сверялись со сканом с помощью Windows OCR, поэтому
    эталон официальных страниц может быть смещён в пользу Windows OCR; несмещённая оценка — синтетические страницы.
Категории ошибок: текст, число_дата, марка (обозначения кабелей и материалов — только синтетика), юридическое
(отрицания, исключения, условия, модальность), таблица (синтетическая S2). Два чтения ОДНОГО изображения разными OCR
не являются независимым подтверждением (F2): отчёт показывает совпадающие ошибки, которые сравнение не обнаруживает."""
import argparse, json, re, sys
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
ENGINES = ("win", "tess_fast", "tess_best")
NAMES = {"win": "Windows.Media.Ocr (ru)", "tess_fast": "Tesseract 5.5.3 rus+eng (tessdata fast)",
         "tess_best": "Tesseract 5.5.3 rus+eng (tessdata_best)"}
LEGAL = {"не", "ни", "нет", "без", "кроме", "исключением", "исключения", "только", "либо", "или", "должен", "должна",
         "должно", "должны", "обязан", "обязаны", "допускается", "запрещается", "вправе", "может", "могут", "менее",
         "более", "свыше", "если", "случае", "иное", "отсутствует", "отсутствия", "подлежит", "подлежащая", "подлежащие"}
EDGE = "()«»\"'“”„,.;:!?[]"
FOLD = str.maketrans("ABCEHKMOPTXaceopxyBb3", "АВСЕНКМОРТХасеорхуВЬЗ")


def nt(w, strict=False):
    w = w.strip(EDGE).replace("ё", "е").replace("Ё", "Е").replace("№", "N").replace("—", "-").replace("–", "-")
    return w if strict else w.lower().translate(str.maketrans("abcehkmoptxy", "авсенкмортху"))


def nt_fold(w):
    return nt(w).translate(FOLD).replace("x", "х")


def cat(tok):
    t = nt(tok)
    if any(c.isdigit() for c in t):
        return "число_дата"
    return "юридическое" if t in LEGAL else "текст"


def lev(a, b):
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def file_stem(path):
    """Имя файла без расширения из пути, записанного в JSON чтения. Пути записаны в Windows (C:\\…\\S1.png);
    PureWindowsPath разбирает и «\\», и «/», поэтому результат одинаков в Windows и Linux."""
    return PureWindowsPath(str(path)).stem


def file_name(path):
    return PureWindowsPath(str(path)).name


def load(raw, s, e):
    return json.loads((raw / f"{s}_{e}.json").read_text(encoding="utf-8"))


def stream(page):
    ws = sorted(page["words"], key=lambda w: (w["l"], w["x"]))
    return [w["t"] for w in ws if _word(w["t"])]


def _word(t):
    """Слово, а не знак препинания (тире выключки строки и т. п. в метрику не входят)."""
    return any(c.isalnum() for c in nt(t))


# ---------------------------------------------------------------- официальные страницы: выравнивание пунктов
def semiglobal(G, T):
    """Полуглобальное выравнивание слов G (эталон) в T: -> [(эталон, OCR | None)], вставки, начало, конец."""
    n, m = len(G), len(T)
    INF = 10 ** 9
    D = [[0] * (m + 1)] + [[INF] * (m + 1) for _ in range(n)]
    for i in range(1, n + 1):
        D[i][0] = i
        gi = G[i - 1]
        Di, Dp = D[i], D[i - 1]
        for j in range(1, m + 1):
            Di[j] = min(Dp[j - 1] + (gi != T[j - 1]), Dp[j] + 1, Di[j - 1] + 1)
    j = min(range(m + 1), key=lambda k: D[n][k])
    end, i, pairs, ins = j, n, [], 0
    while i > 0:
        if j > 0 and D[i][j] == D[i - 1][j - 1] + (G[i - 1] != T[j - 1]):
            pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif D[i][j] == D[i - 1][j] + 1:
            pairs.append((i - 1, None))
            i -= 1
        else:
            ins += 1
            j -= 1
    return pairs[::-1], ins, j, end


def official_gt():
    cc = json.loads((ROOT / "profiles" / "basis" / "crosscheck_344.json").read_text(encoding="utf-8"))
    reg = json.loads((ROOT / "profiles" / "basis" / "registry_p0.2.2n.json").read_text(encoding="utf-8"))
    rng = {"приказ": [1, 2], "состав": [3, 4], "порядок": [27, 28, 29]}
    out = []
    for r in cc:
        if "369" in r["label"]:
            continue
        out.append({"set": "off344", "ref": f"344/пр {r['part']} п. {r['no']}", "pages": rng[r["part"]],
                    "text": r["text"], "status": r["status"]})
    p5 = next(c for c in reg["clauses"] if c["doc"] == "344/пр" and c.get("part") == "порядок" and c["no"] == "5")
    v2 = [v for v in p5["versions"] if v.get("amended_by")][0]["text"]
    out.append({"set": "off369", "ref": "369/пр: подпункты «в», «г» п. 5", "pages": [1, 2],
                "text": v2[v2.index(" в) ") + 1:], "status": "сверено"})
    return out


def eval_official(raw):
    res = {e: {"по_пунктам": [], "итого": {}} for e in ENGINES}
    outcome = {e: {} for e in ENGINES}
    pages = {s: {e: load(raw, s, e) for e in ENGINES} for s in ("off344", "off369")}
    for k, g in enumerate(official_gt()):
        G_raw = [w for w in g["text"].split() if _word(w)]
        G = [nt(w) for w in G_raw]
        for e in ENGINES:
            pg = pages[g["set"]][e]
            T_raw = [t for i in g["pages"] for t in stream(pg[i - 1 if g["set"] == "off369" else
                                                               {1: 0, 2: 1, 3: 2, 4: 3, 27: 4, 28: 5, 29: 6}[i]])]
            T = [nt(t) for t in T_raw]
            pairs, ins, a, b = semiglobal(G, T)
            st = {c: [0, 0] for c in ("текст", "число_дата", "юридическое")}
            errs = []
            for gi, tj in pairs:
                c = cat(G_raw[gi])
                st[c][0] += 1
                ok = tj is not None and T[tj] == G[gi]
                st[c][1] += 0 if ok else 1
                outcome[e][(k, gi)] = None if ok else (T[tj] if tj is not None else "∅")
                if not ok:
                    errs.append(f"«{G_raw[gi]}» → «{T_raw[tj] if tj is not None else '∅'}» ({c})")
            cer = lev(" ".join(G), " ".join(T[a:b])) / max(1, len(" ".join(G)))
            res[e]["по_пунктам"].append({"пункт": g["ref"], "слов": len(G), "ошибок_слов": sum(v[1] for v in st.values()),
                                         "вставок": ins, "CER": round(cer, 4), "по_категориям": st,
                                         "ошибки": errs[:12]})
    for e in ENGINES:
        tot = {c: [0, 0] for c in ("текст", "число_дата", "юридическое")}
        ins = cerw = n = 0
        for r in res[e]["по_пунктам"]:
            for c, v in r["по_категориям"].items():
                tot[c][0] += v[0]
                tot[c][1] += v[1]
            ins += r["вставок"]
            cerw += r["CER"] * r["слов"]
            n += r["слов"]
        res[e]["итого"] = {"слов": n, "WER": round((sum(v[1] for v in tot.values()) + ins) / n, 4),
                           "CER_взвеш": round(cerw / n, 4), "вставок": ins,
                           **{c: {"слов": v[0], "ошибок": v[1], "доля": round(v[1] / max(1, v[0]), 4)} for c, v in tot.items()}}
    return res, outcome


# ---------------------------------------------------------------- синтетика: сопоставление по рамкам
def eval_synth(raw):
    gt = json.loads((ROOT / "tests" / "data" / "ocr_control" / "gt.json").read_text(encoding="utf-8"))["страницы"]
    out = {e: {} for e in ENGINES}
    outcome = {e: {} for e in ENGINES}
    for e in ENGINES:
        pages = {file_stem(p["file"]): p for p in load(raw, "synth", e)}
        for name, g in gt.items():
            ws = pages[name]["words"]
            used = set()
            cats = {}
            ious, offs, strict_ok, fold_ok = [], [], 0, 0
            for gi, gw in enumerate(g["words"]):
                x1, y1, x2, y2 = gw["bbox"]
                hh = (y2 - y1) * 0.35
                hit = [i for i, w in enumerate(ws) if x1 - hh <= w["x"] + w["w"] / 2 <= x2 + hh and
                       y1 - hh <= w["y"] + w["h"] / 2 <= y2 + hh]
                used.update(hit)
                txt = " ".join(ws[i]["t"] for i in sorted(hit, key=lambda i: ws[i]["x"]))
                c = gw["cat"]
                cats.setdefault(c, [0, 0, 0])
                cats[c][0] += 1
                strict = nt(txt, True) == nt(gw["t"], True)
                lenient = nt(txt) == nt(gw["t"])
                folded = nt_fold(txt) == nt_fold(gw["t"])
                cats[c][1] += 0 if (strict if c == "марка" else lenient) else 1
                cats[c][2] += 0 if folded else 1
                outcome[e][(name, gi)] = None if (strict if c == "марка" else lenient) else (txt or "∅")
                if len(hit) == 1:
                    w = ws[hit[0]]
                    a = [w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"]]
                    ix = max(0, min(a[2], x2) - max(a[0], x1)) * max(0, min(a[3], y2) - max(a[1], y1))
                    un = (a[2] - a[0]) * (a[3] - a[1]) + (x2 - x1) * (y2 - y1) - ix
                    ious.append(ix / un if un else 0)
                    offs.append(((a[0] + a[2] - x1 - x2) ** 2 / 4 + (a[1] + a[3] - y1 - y2) ** 2 / 4) ** 0.5)
            table = None
            if g.get("cells"):
                ok = 0
                for cl in g["cells"]:
                    gws = [w for w in g["words"] if w.get("cell") == [cl["row"], cl["col"]]]
                    if all(outcome[e][(name, g["words"].index(w))] is None for w in gws):
                        ok += 1
                table = {"ячеек": len(g["cells"]), "ячеек_без_ошибок": ok, "доля_ошибок": round(1 - ok / len(g["cells"]), 4)}
            out[e][name] = {"вид": g["вид"], "слов": len(g["words"]),
                            "лишних_слов_OCR": len([i for i in range(len(ws)) if i not in used]),
                            "по_категориям": {c: {"слов": v[0], "ошибок": v[1], "доля": round(v[1] / v[0], 4),
                                                  "ошибок_без_учёта_начертания": v[2]} for c, v in cats.items()},
                            "таблица": table,
                            "координаты": {"слов_с_одной_рамкой": len(ious),
                                           "IoU_не_менее_0.5": round(sum(1 for x in ious if x >= 0.5) / max(1, len(ious)), 4),
                                           "IoU_медиана": round(sorted(ious)[len(ious) // 2], 3) if ious else None,
                                           "смещение_центра_px_медиана": round(sorted(offs)[len(offs) // 2], 1) if offs else None}}
    return out, outcome, gt


def coincident(outcomes, a, b):
    """Пары движков: сколько эталонных слов ошибочны у обоих одинаково (не обнаруживается сравнением)."""
    oa, ob = outcomes[a], outcomes[b]
    keys = set(oa) & set(ob)
    r = {"слов": len(keys), "оба_верно": 0, "ошибка_одного": 0, "оба_ошибка_разные": 0, "оба_ошибка_одинаковая": 0}
    for k in keys:
        x, y = oa[k], ob[k]
        if x is None and y is None:
            r["оба_верно"] += 1
        elif x is None or y is None:
            r["ошибка_одного"] += 1
        elif x == y:
            r["оба_ошибка_одинаковая"] += 1
        else:
            r["оба_ошибка_разные"] += 1
    errs = r["ошибка_одного"] + r["оба_ошибка_разные"] + r["оба_ошибка_одинаковая"]
    r["доля_ошибок_выявляемых_расхождением"] = round((errs - r["оба_ошибка_одинаковая"]) / errs, 4) if errs else None
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    raw = Path(a.raw)
    off, o1 = eval_official(raw)
    syn, o2, gt = eval_synth(raw)
    outcomes = {e: {**{("off",) + k: v for k, v in o1[e].items()}, **{("syn",) + k: v for k, v in o2[e].items()}}
                for e in ENGINES}
    pairs = {f"{x}+{y}": coincident(outcomes, x, y) for x, y in (("win", "tess_best"), ("win", "tess_fast"),
                                                                 ("tess_fast", "tess_best"))}
    examples = {}
    for e in ENGINES:
        ex = []
        for name, g in gt.items():
            for gi, gw in enumerate(g["words"]):
                v = o2[e].get((name, gi))
                if v is not None and gw["cat"] in ("марка", "число_дата", "юридическое"):
                    ex.append(f"{name}: «{gw['t']}» → «{v}» ({gw['cat']})")
        examples[e] = ex[:40]
    speed = {}
    for e in ENGINES[1:]:
        for s in ("off344", "off369", "synth"):
            d = load(raw, s, e)
            speed.setdefault(e, {"страниц": 0, "секунд": 0.0})
            speed[e]["страниц"] += len(d)
            speed[e]["секунд"] = round(speed[e]["секунд"] + sum(p.get("seconds", 0) for p in d), 1)
    res = {"движки": NAMES, "официальные_сканы": off, "синтетика": syn, "совпадающие_ошибки": pairs,
           "примеры_ошибок_синтетики": examples, "скорость_tesseract": speed,
           "ограничения": ["эталон официальных страниц сверялся с помощью Windows OCR — возможное смещение в его пользу",
                           "марки кабелей и таблицы оцениваются только на синтетических страницах",
                           "синтетика набрана шрифтами Times New Roman / Arial; реальные сканы ИД разнообразнее"]}
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    summ = {e: {"офиц_WER": off[e]["итого"]["WER"], "офиц_числа": off[e]["итого"]["число_дата"]["доля"],
                "офиц_юрид": off[e]["итого"]["юридическое"]["доля"],
                **{n: {c: v["доля"] for c, v in syn[e][n]["по_категориям"].items()} for n in syn[e]}} for e in ENGINES}
    print(json.dumps({"сводка": summ, "совпадающие": pairs}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
