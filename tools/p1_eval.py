#!/usr/bin/env python3
"""P1-MVP: оценка автоматического чтения по независимой разметке контрольного комплекта.

    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/p1_eval.py --read <result.json> --markup <markup.json> --out <eval.json>

Категории по каждому размеченному значению:
  верно           — совпадает после нормализации пробелов и тире;
  верно_пробелы   — отличается только пробелами внутри значения (OCR вставляет/теряет пробелы); отдельный учёт;
  начертание_с_пометкой — совпадает только без учёта латиницы/кириллицы/регистра (P1A04): для номеров и марок это
                    ДРУГОЕ значение; засчитывается не как «верно», а как требующее сверки (значение помечено «ВИЗ»);
  НАЧЕРТАНИЕ_БЕЗ_ПОМЕТКИ — то же, но без пометки «ВИЗ»: ложное надёжное прочтение (входит в риск, как ЛОЖНОЕ);
  не_прочитано    — значение оставлено неопределённым (без догадки) — допустимо, но снижает полноту;
  неверно_с_пометкой — значение ошибочно, но помечено «требуется визуальная сверка»;
  ЛОЖНОЕ          — значение ошибочно и подано как надёжное (без пометки) — главный показатель риска.
Отдельно: границы и вид логических документов, страница происхождения, неподдерживаемые файлы, и ОБЪЁМ ОЦЕНКИ
(P1A06): извлечённые значения вне разметки («неоценённых_полей») не считаются ошибками, но и не входят в «0 ложных»
— показатель относится только к размеченным значениям."""
import argparse, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pto_reader.segment import norm, fold  # noqa: E402


def n2(s):
    return re.sub(r"\s*([–—-])\s*", "-", norm(str(s))).strip(" .;,")


def _nows(s):
    return re.sub(r"\s+", "", n2(s))


def judge(truth, got):
    if got is None or not isinstance(got, dict) or got.get("value") is None:
        return "не_прочитано"
    v = got["value"]
    flagged = bool(got.get("needs_visual"))
    pairs = list(zip(truth, v)) if isinstance(truth, list) and isinstance(v, list) else [(truth, v)]
    if isinstance(truth, list) and (not isinstance(v, list) or len(v) != len(truth)):
        return "неверно_с_пометкой" if flagged else "ЛОЖНОЕ"
    if all(n2(a) == n2(b) for a, b in pairs):
        return "верно"
    if all(_nows(a) == _nows(b) for a, b in pairs):
        return "верно_пробелы"
    if all(fold(a) == fold(b) for a, b in pairs):
        # латиница/кириллица или регистр: для номера/марки это другое значение — без подтверждения не «верно»
        return "начертание_с_пометкой" if flagged else "НАЧЕРТАНИЕ_БЕЗ_ПОМЕТКИ"
    return "неверно_с_пометкой" if flagged else "ЛОЖНОЕ"


RISK = ("ЛОЖНОЕ", "НАЧЕРТАНИЕ_БЕЗ_ПОМЕТКИ")


def _extracted(fields, prefix=""):
    """Пути извлечённых значений (с непустым value) в полях документа."""
    out = []
    for k, v in (fields or {}).items():
        path = f"{prefix}{k}"
        if isinstance(v, dict) and "value" in v:
            if v.get("value") is not None:
                out.append(path)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                if isinstance(x, dict) and "value" in x:
                    if x.get("value") is not None:
                        out.append(f"{path}[{i}]")
                elif isinstance(x, dict):
                    out += _extracted(x, f"{path}[{i}].")
        elif isinstance(v, dict):
            out += _extracted(v, path + ".")
    return out


def _scored_paths(mfields):
    """Пути, которые разметка оценивает (для сопоставления с извлечёнными)."""
    out = set()
    for k, t in mfields.items():
        if k in ("материалы", "позиции") and isinstance(t, list):
            for i, it in enumerate(t):
                for kk in it:
                    out.add(f"{k}[{i}].{kk}")
        else:
            out.add(k)
    return out


def evaluate(read, mk):
    docs = {(d["файл"], d["страницы"][0]): d for d in read["документы"]}
    out = {"документы": [], "значения": [], "итог": {}}
    for m in mk["логические_документы"]:
        d = docs.get((m["файл"], m["страницы"][0]))
        rec = {"файл": m["файл"], "страницы": m["страницы"], "тип": m["тип"], "слой": m["слой"],
               "найден": bool(d), "границы_верны": bool(d) and d["страницы"] == m["страницы"],
               "вид_верен": bool(d) and d["тип"] == m["тип"]}
        out["документы"].append(rec)
        if not d:
            continue
        f = d["поля"]
        for k, t in m["поля"].items():
            if k == "материалы":
                got = f.get("материалы")
                for i, mt in enumerate(t):
                    gm = got[i] if isinstance(got, list) and i < len(got) else {}
                    for kk, tv in mt.items():
                        out["значения"].append(_rec(m, f"материалы[{i}].{kk}", tv, gm.get(kk)))
                if isinstance(got, list) and len(got) != len(t):
                    out["значения"].append({"документ": f"{m['файл']} стр. {m['страницы'][0]}", "поле": "материалы.число",
                                            "истина": len(t), "прочитано": len(got), "оценка": "ЛОЖНОЕ", "слой": m["слой"]})
            elif k == "позиции":
                gp = f.get("позиции", [])
                for i, pt in enumerate(t):
                    g = gp[i] if i < len(gp) else {}
                    for kk, tv in pt.items():
                        out["значения"].append(_rec(m, f"позиции[{i}].{kk}", tv, {"value": g.get(kk)} if g else None))
            else:
                r = _rec(m, k, t, f.get(k))
                pg = (m.get("страница_полей") or {}).get(k)
                if pg and isinstance(f.get(k), dict) and f[k].get("page") is not None:
                    r["страница_верна"] = f[k]["page"] == pg
                out["значения"].append(r)
    cats = {}
    by_layer = {}
    for v in out["значения"]:
        cats[v["оценка"]] = cats.get(v["оценка"], 0) + 1
        bl = by_layer.setdefault(v["слой"], {})
        bl[v["оценка"]] = bl.get(v["оценка"], 0) + 1
    # P1A06: извлечённые, но не размеченные значения — вне оценки (не ошибки, но и не «верно»)
    unscored = []
    marked = {(m["файл"], m["страницы"][0]): m for m in mk["логические_документы"]}
    for d in read["документы"]:
        m = marked.get((d["файл"], d["страницы"][0]))
        scored = _scored_paths(m["поля"]) if m else set()
        for path in _extracted(d["поля"]):
            # список значений поля (марки) оценивается целиком: «марки» покрывает «марки[i]»
            if path in scored or path.split("[")[0] in scored and not path.startswith("материалы"):
                continue
            unscored.append({"документ": f"{d['файл']} стр. {d['страницы'][0]}", "поле": path,
                             "причина": "нет в разметке" if m else "документ не размечен"})
    out["вне_оценки"] = unscored
    unsup = {p["файл"] for p in read["проблемы"] if p["вид"] == "неподдерживаемый формат"}
    pages_checked = [v for v in out["значения"] if "страница_верна" in v]
    out["итог"] = {
        "документов_размечено": len(out["документы"]),
        "границы_верны": sum(d["границы_верны"] for d in out["документы"]),
        "вид_верен": sum(d["вид_верен"] for d in out["документы"]),
        "лишних_документов": len(read["документы"]) - sum(d["найден"] for d in out["документы"]),
        "значений": len(out["значения"]), **cats,
        "ложных_надёжных": sum(cats.get(k, 0) for k in RISK),
        "неоценённых_полей": len(unscored),
        "область_оценки": ("показатели относятся только к размеченным значениям; значения вне разметки "
                           "перечислены в «вне_оценки» и в оценке не участвовали"),
        "страница_происхождения_верна": f"{sum(v['страница_верна'] for v in pages_checked)}/{len(pages_checked)}",
        "неподдерживаемые_обнаружены": sorted(unsup) == sorted(mk.get("неподдерживаемые", [])),
        "по_слоям": by_layer}
    return out


def _rec(m, key, truth, got):
    return {"документ": f"{m['файл']} стр. {m['страницы'][0]}", "поле": key, "истина": truth,
            "прочитано": got.get("value") if isinstance(got, dict) else None,
            "ВИЗ": bool(isinstance(got, dict) and got.get("needs_visual")), "оценка": judge(truth, got), "слой": m["слой"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--read", required=True)
    ap.add_argument("--markup", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    r = evaluate(json.loads(Path(a.read).read_text(encoding="utf-8")), json.loads(Path(a.markup).read_text(encoding="utf-8")))
    Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(r["итог"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
