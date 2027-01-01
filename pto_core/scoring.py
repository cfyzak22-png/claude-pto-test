"""Оценка точности по эталонному реестру и повторяемость.

Эталон: {"items": [{"id", "match": {rule, lineage, field, subject, attribute}, "label", "expected_class",
                    "expected_priority" (необязательно)}]}.
Метки: ИСТИННАЯ_ОШИБКА | ЛОЖНОЕ | ВОПРОС | СПОРНО_ВНЕ_ЭТАЛОНА | ТРЕБУЕТ_ВНЕШНЕЙ_ПРОВЕРКИ.
Для ИСТИННАЯ_ОШИБКА поле expected_class обязательно: оценивается не только обнаружение, но и класс (дефект D03).
Соответствие эталону — по якорю (подмножество полей match; lineage — входит в список документов якоря).
Определения метрик (по экспорту 04_Свод_замечаний.json, учитываются активные и временные замечания):
  выдано_в_02_р1      — замечания раздела 1;
  обнаружено          — эталоны ИСТИННАЯ_ОШИБКА, для которых есть замечание раздела 1 любого класса;
  TP                  — эталоны ИСТИННАЯ_ОШИБКА, для которых есть замечание раздела 1 ПРАВИЛЬНОГО класса;
  FN                  — эталоны ИСТИННАЯ_ОШИБКА без замечания правильного класса (как: найдено с неверным классом /
                        найдено как вопрос / найдено, но не выдано / не найдено);
  неверный_класс      — замечания раздела 1, соответствующие ИСТИННАЯ_ОШИБКА, но иного класса (по замечаниям);
  FP                  — замечания раздела 1, соответствующие эталону ЛОЖНОЕ;
  пересерьёзность     — замечания раздела 1, соответствующие эталону ВОПРОС;
  ложные_в_02         — FP + пересерьёзность;
  точность            — TP / (TP + FP + пересерьёзность + неверный_класс) по размеченной части;
                        неразмеченные выдачи перечисляются отдельно и в точность не входят;
  полнота             — TP / (TP + FN); полнота_обнаружения — обнаружено / число ИСТИННАЯ_ОШИБКА;
  полнота_по_классам  — по ожидаемому классу, с учётом правильности класса;
  серьёзность         — для эталонов с expected_priority: доля правильно классифицированных замечаний с верным
                        приоритетом; ошибки перечисляются в «неверная_серьёзность»;
  ловушки             — доля эталонов ЛОЖНОЕ без замечания раздела 1.
Сопоставление однозначно (P0.1-FIX2, N03): TP — максимальное паросочетание «эталон ↔ замечание», одно замечание
засчитывается не более чем за один эталон; одинаковые условия match в эталоне — ошибка (ValueError);
замечания, подходящие под несколько эталонов, перечисляются в «коллизии» (сопоставление_однозначно = False).
FP и пересерьёзность считаются по уникальным замечаниям."""
import json
from itertools import combinations

LABELS = ("ИСТИННАЯ_ОШИБКА", "ЛОЖНОЕ", "ВОПРОС", "СПОРНО_ВНЕ_ЭТАЛОНА", "ТРЕБУЕТ_ВНЕШНЕЙ_ПРОВЕРКИ")
ACTIVE = ("открыто",)


def matches(issue, m):
    a = issue["якорь"]
    for k, v in m.items():
        if k == "lineage":
            if v not in a.get("lineages", []):
                return False
        elif k == "rule" and isinstance(v, list):
            if a.get("rule") not in v:
                return False
        elif a.get(k, "") != v:
            return False
    return True


def _r(x, y):
    return round(x / y, 4) if y else None


def _max_matching(cands):
    """Максимальное паросочетание «эталон → замечание» (каждое замечание — не более одного эталона).
    cands: {эталон: [ID замечаний]} -> {эталон: ID}."""
    owner = {}

    def aug(g, seen):
        for i in cands[g]:
            if i in seen:
                continue
            seen.add(i)
            if i not in owner or aug(owner[i], seen):
                owner[i] = g
                return True
        return False

    for g in sorted(cands, key=lambda x: (len(cands[x]), x)):
        aug(g, set())
    return {g: i for i, g in owner.items()}


def validate_gold(items):
    from .util import canon
    ids, masks = set(), {}
    for g in items:
        if g["label"] not in LABELS:
            raise ValueError(f"эталон {g['id']}: неизвестная метка {g['label']}")
        if g["label"] == "ИСТИННАЯ_ОШИБКА" and not g.get("expected_class"):
            raise ValueError(f"эталон {g['id']}: для ИСТИННАЯ_ОШИБКА обязателен expected_class")
        if g["id"] in ids:
            raise ValueError(f"эталон: повтор идентификатора {g['id']}")
        ids.add(g["id"])
        m = canon(g["match"])
        if m in masks:
            raise ValueError(f"неоднозначный эталон: {masks[m]} и {g['id']} имеют одинаковое условие сопоставления "
                             f"{g['match']} — одно замечание нельзя засчитать за две ошибки; уточните match")
        masks[m] = g["id"]


def score(export, gold):
    """Оценка с однозначным сопоставлением (дефект N03): одно замечание засчитывается не более чем за один эталон."""
    items = gold["items"]
    validate_gold(items)
    issues = [i for i in export["замечания"] if i["статус"] in ACTIVE or i["временный"]]
    s1 = [i for i in issues if i["раздел_02"] == 1]
    by_id = {i["ID"]: i for i in issues}
    res = {"TP": [], "FN": [], "FP": [], "пересерьёзность": [], "неверный_класс": [], "неверная_серьёзность": [],
           "ловушки_пройдены": [], "ловушки_провалены": [], "неразмечено_в_02_р1": [], "по_классам": {},
           "коллизии": []}
    hits = {g["id"]: [i for i in issues if matches(i, g["match"])] for g in items}
    gmap = {g["id"]: g for g in items}
    # коллизии: замечание раздела 1 подходит под несколько эталонов
    owners = {}
    for g in items:
        for i in hits[g["id"]]:
            if i["раздел_02"] == 1:
                owners.setdefault(i["ID"], []).append(g["id"])
    for iid, gs in sorted(owners.items()):
        if len(gs) > 1:
            res["коллизии"].append({"замечание": iid, "эталоны": gs, "метки": sorted({gmap[g]["label"] for g in gs})})
    true_items = [g for g in items if g["label"] == "ИСТИННАЯ_ОШИБКА"]
    good = {g["id"]: [i["ID"] for i in hits[g["id"]] if i["раздел_02"] == 1 and i["класс"] == g["expected_class"]]
            for g in true_items}
    anycls = {g["id"]: [i["ID"] for i in hits[g["id"]] if i["раздел_02"] == 1] for g in true_items}
    tp_map = _max_matching(good)
    det_map = _max_matching(anycls)
    used = set(tp_map.values())
    for g in true_items:
        cls = g["expected_class"]
        pc = res["по_классам"].setdefault(cls, {"TP": 0, "FN": 0})
        if g["id"] in tp_map:
            iid = tp_map[g["id"]]
            res["TP"].append({"эталон": g["id"], "замечание": iid})
            pc["TP"] += 1
            if g.get("expected_priority"):
                pr = by_id[iid].get("приоритет")
                if pr != g["expected_priority"]:
                    res["неверная_серьёзность"].append({"эталон": g["id"], "замечание": iid,
                                                        "ожидался": g["expected_priority"], "выдан": pr})
            continue
        hit = hits[g["id"]]
        bad = [i for i in hit if i["раздел_02"] == 1 and i["класс"] != cls]
        taken = [i for i in good[g["id"]] if i in used]
        how = ("подходящее замечание уже засчитано за другой эталон: " + ", ".join(taken) if taken else
               "найдено с неверным классом: " + ", ".join(sorted({i["класс"] for i in bad})) + f" вместо {cls}" if bad else
               "найдено как вопрос" if any(i["класс"] == "ВОПРОС" for i in hit) else
               "найдено, но не выдано" if hit else "не найдено")
        res["FN"].append({"эталон": g["id"], "как": how, "замечания": [i["ID"] for i in hit],
                          "причины": [r for i in hit for r in i.get("причины_недопуска", []) + i.get("причины_класса", [])]})
        pc["FN"] += 1
    # неверный класс: замечания раздела 1 под ИСТИННАЯ_ОШИБКА, не засчитанные TP и имеющие иной класс
    seen_wrong = set()
    for g in true_items:
        for i in hits[g["id"]]:
            if i["раздел_02"] == 1 and i["класс"] != g["expected_class"] and i["ID"] not in used and i["ID"] not in seen_wrong:
                seen_wrong.add(i["ID"])
                res["неверный_класс"].append({"эталон": g["id"], "замечание": i["ID"], "ожидался": g["expected_class"],
                                              "выдан": i["класс"]})
    matched_s1 = set(owners)
    fp_ids, over_ids = set(), set()
    for g in items:
        hit1 = [i["ID"] for i in hits[g["id"]] if i["раздел_02"] == 1]
        if g["label"] == "ЛОЖНОЕ":
            if hit1:
                res["FP"].append({"эталон": g["id"], "замечания": hit1})
                res["ловушки_провалены"].append(g["id"])
                fp_ids |= set(hit1)
            else:
                res["ловушки_пройдены"].append(g["id"])
        elif g["label"] == "ВОПРОС" and hit1:
            res["пересерьёзность"].append({"эталон": g["id"], "замечания": hit1})
            over_ids |= set(hit1)
    res["неразмечено_в_02_р1"] = sorted(i["ID"] for i in s1 if i["ID"] not in matched_s1)
    tp, fn = len(res["TP"]), len(res["FN"])
    fp, over, wrong = len(fp_ids), len(over_ids - fp_ids), len(res["неверный_класс"])
    traps = len(res["ловушки_пройдены"]) + len(res["ловушки_провалены"])
    sev_checked = sum(1 for x in res["TP"] if gmap[x["эталон"]].get("expected_priority"))
    res["сводка"] = {
        "выдано_в_02_р1": len(s1), "обнаружено": len(det_map), "TP": tp, "FN": fn, "неверный_класс": wrong,
        "FP": fp, "пересерьёзность": over, "ложные_в_02": fp + over,
        "точность": _r(tp, tp + fp + over + wrong),
        "полнота": _r(tp, tp + fn), "полнота_обнаружения": _r(len(det_map), len(true_items)),
        "серьёзность_проверено": sev_checked,
        "серьёзность_верна": _r(sev_checked - len(res["неверная_серьёзность"]), sev_checked),
        "ловушки_доля": _r(len(res["ловушки_пройдены"]), traps),
        "неразмечено_в_02_р1": len(res["неразмечено_в_02_р1"]),
        "коллизий": len(res["коллизии"]), "сопоставление_однозначно": not res["коллизии"],
        "полнота_по_классам": {k: _r(v["TP"], v["TP"] + v["FN"]) for k, v in res["по_классам"].items()}}
    return res


def repeatability(exports):
    """Повторяемость по нескольким прогонам: средний Jaccard множеств якорей раздела 1 и доля смены класса/раздела."""
    sets = [{i["якорь_ключ"] for i in e["замечания"] if i["раздел_02"] == 1} for e in exports]
    pairs = list(combinations(range(len(sets)), 2))
    jac = [(len(sets[a] & sets[b]) / len(sets[a] | sets[b])) if (sets[a] | sets[b]) else 1.0 for a, b in pairs]
    states = [{i["якорь_ключ"]: (i["класс"], i["раздел_02"]) for i in e["замечания"] if i["статус"] in ACTIVE}
              for e in exports]
    allk = set().union(*[set(s) for s in states]) if states else set()
    flips = sum(1 for k in allk if len({s.get(k) for s in states}) > 1)
    return {"прогонов": len(exports), "jaccard_средний": round(sum(jac) / len(jac), 4) if jac else 1.0,
            "jaccard_мин": round(min(jac), 4) if jac else 1.0,
            "якорей": len(allk), "смена_класса_или_раздела": flips,
            "доля_смены": round(flips / len(allk), 4) if allk else 0.0}


def id_stability(before, after):
    """Стабильность ID между двумя экспортами: те же якоря — те же ID; дубли активных ID на один якорь."""
    def amap(e):
        m = {}
        for i in e["замечания"]:
            if i["статус"] != "объединено" and not i["временный"]:
                m.setdefault(i["якорь_ключ"], set()).add(i["ID"])
        return m
    b, a = amap(before), amap(after)
    changed = sorted(k for k in set(b) & set(a) if b[k] != a[k])
    dups = sorted(k for k, v in a.items() if len(v) > 1)
    ids_b = {i["ID"] for i in before["замечания"]}
    ids_a = {i["ID"] for i in after["замечания"]}
    return {"общих_якорей": len(set(b) & set(a)), "ID_изменились": len(changed), "дубли": len(dups),
            "пропали_ID": sorted(ids_b - ids_a), "стабильно": not changed and not dups and not (ids_b - ids_a)}


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)
