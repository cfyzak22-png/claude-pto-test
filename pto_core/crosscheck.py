"""Перекрёстная проверка значений между ВСЕМИ загруженными источниками.

Значения сравниваются только при установленной связи с одним объектом (subject) и одной характеристикой
(attribute); для характеристик, зависящих от периода и вида работ (количество, длина), — ещё и при совпадении
вида работ, области (scope) и периода. Иначе пара не сравнивается, а причина записывается в xskip — это не замечание.
Слои (РД, изменение РД, смета, ИД, документ качества) различаются; между слоями ничего не суммируется.

Логика выводов:
  ИД ↔ РД (или утверждённое изменение РД с B3) — CROSS_RD; ИД ↔ документ качества — CROSS_QD;
  ИД ↔ смета — CROSS_EST (внутреннее); смета ↔ РД — CROSS_EST_RD (внутреннее);
  если для объекта нет ни РД, ни документа качества — противоречие документов ИД между собой — CROSS_ID.
  Различие написаний при равных нормализованных значениях (кириллица/латиница, «З»/«3») — RAW_SPELLING.
Согласования НЕ отменяют доказанного различия: они добавляют пояснение и вопрос о внесении изменения в РД."""
import json
from itertools import combinations
from .normalize import compare, raw_spelling_diffs, char_name
from .facts import active_facts, attr_props
from .basis import approval_items, basis_level
from .intake import new_run

RULES = ("CROSS_RD", "CROSS_QD", "CROSS_EST", "CROSS_EST_RD", "CROSS_ID", "CROSS_RD_INTERNAL", "RAW_SPELLING",
         "Q_RD_CHANGE", "CROSS_RD_Q", "CROSS_QD_Q", "CROSS_ID_Q")


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def comparable(a, b):
    """-> (bool, причина). Только один объект, одна характеристика, тот же вид работ и период, где это важно."""
    if a["subject_id"] != b["subject_id"] or a["attribute"] != b["attribute"]:
        return False, "разные объекты или характеристики"
    _, per, work = attr_props(a["attribute"])
    if work and (not a["work_type"] or not b["work_type"] or a["work_type"] != b["work_type"]):
        return False, f"вид работ не установлен или различается («{a['work_type']}» / «{b['work_type']}»)"
    if per and (a["scope"], a["period_from"], a["period_to"]) != (b["scope"], b["period_from"], b["period_to"]):
        return False, (f"область или период различаются ({a['scope'] or '—'} {a['period_from']}–{a['period_to']} / "
                       f"{b['scope'] or '—'} {b['period_from']}–{b['period_to']})")
    return True, ""


def _loc(f):
    return f"{f['lineage_key']}{(', ' + f['field_path']) if f['field_path'] else ''}"


def _proposal(rule, kind, f_anchor, facts, subj_key, attr, title, fix_text="", fix_values=(), question="",
              audience="подрядчик", priority="техническое", ctx="", lineages=None, notes=(), field=None):
    lin = sorted(set(lineages if lineages is not None else [f_anchor["lineage_key"]]))
    return {"rule": rule, "kind": kind,
            "anchor": {"rule": rule, "lineages": lin, "field": field if field is not None else (f_anchor or {}).get("field_path", ""),
                       "subject": subj_key, "attribute": attr, "ctx": ctx},
            "facts": [f["id"] for f in facts], "evidence": [], "text_blocks": [], "basis_id": None,
            "conclusion": "C-det", "priority": priority, "audience": audience, "title": title,
            "question": question, "fix_text": fix_text, "fix_values": list(fix_values),
            "series_key": f"{subj_key}|{attr}|{rule}", "notes": list(notes),
            "docversions": sorted({f["docversion_id"] for f in facts})}


def run(store, actor="система"):
    """Выполнить перекрёстную проверку. -> (run_id, предложения, сводка). Записи xskip и conflict — в той же транзакции."""
    facts = active_facts(store)
    subj = {s["id"]: s for s in store.q("SELECT * FROM subject")}
    groups = {}
    for f in facts:
        groups.setdefault((f["subject_id"], f["attribute"]), []).append(f)
    proposals, skips, conflicts = [], [], []
    for (sid, attr), fs in sorted(groups.items()):
        skey = subj[sid]["key"]
        by = {lay: [f for f in fs if f["layer"] == lay] for lay in ("ИД", "РД", "изменение_РД", "смета", "документ_качества")}
        # конфликт: различные нормализованные значения в кластере (победитель не выбирается)
        vals = {}
        for f in fs:
            vals.setdefault(f["value_norm"], []).append({"факт": f["key"], "документ": f["lineage_key"],
                                                          "слой": f["layer"], "значение": f["value_raw"]})
        if len([v for v in vals if v is not None]) > 1:
            conflicts.append((sid, attr, [{"значение_норм": k, "источники": v} for k, v in sorted(vals.items(), key=lambda x: str(x[0]))]))
        changes_ok = [c for c in by["изменение_РД"] if basis_level(store, c["basis_id"]) >= 3]
        changes_weak = [c for c in by["изменение_РД"] if c not in changes_ok]
        refs = changes_ok or by["РД"]
        # противоречие внутри РД
        for a, b in combinations(refs, 2):
            ok, why = comparable(a, b)
            if ok and compare(a["value_type"], a, b)[0] == "РАЗЛИЧНО":
                proposals.append(_proposal("CROSS_RD_INTERNAL", "question", None, [a, b], skey, attr,
                                           f"Противоречие в РД по «{attr}»: «{a['value_raw']}» ({_loc(a)}) и «{b['value_raw']}» ({_loc(b)})",
                                           question="Какое значение РД действует?", audience="внутреннее",
                                           lineages=[a["lineage_key"], b["lineage_key"]], field=""))
        for f in by["ИД"]:
            proposals += _vs_reference(store, f, refs, "CROSS_RD", "РД", skey, attr, skips, changes_weak, sid)
            proposals += _vs_reference(store, f, by["документ_качества"], "CROSS_QD", "документом качества", skey,
                                       attr, skips, (), sid)
            for e in by["смета"]:
                ok, why = comparable(f, e)
                if not ok:
                    skips.append((sid, attr, f["key"], e["key"], why))
                    continue
                res, det = compare(f["value_type"], f, e)
                if res == "РАЗЛИЧНО":
                    proposals.append(_proposal("CROSS_EST", "discrepancy", f, [f, e], skey, attr,
                                               f"«{attr}»: в {_loc(f)} «{f['value_raw']}», в смете «{e['value_raw']}» ({_loc(e)}). {det}".strip(),
                                               fix_text="Сопоставить с утверждённой сметой; основание отличия указать отдельно",
                                               audience="внутреннее", ctx=e["lineage_key"]))
            # различие написаний при равных нормализованных значениях
            for r in refs + by["документ_качества"]:
                ok, _ = comparable(f, r)
                if ok and f["value_type"] in ("code", "standard") and compare(f["value_type"], f, r)[0] == "РАВНО":
                    d = raw_spelling_diffs(f["value_raw"], r["value_raw"])
                    if d:
                        txt = "; ".join(f"{char_name(x)} вместо {char_name(y)}" for _, x, y in d)
                        proposals.append(_proposal("RAW_SPELLING", "editorial", f, [f, r], skey, attr,
                                                   f"Написание «{f['value_raw']}» ({_loc(f)}) отличается от первоисточника «{r['value_raw']}» ({_loc(r)}): {txt}",
                                                   fix_text=f"Исправить на «{r['value_raw']}» по первоисточнику",
                                                   fix_values=[r["id"]], priority="редакционное", ctx=r["lineage_key"]))
        for e in by["смета"]:
            for r in refs:
                ok, why = comparable(e, r)
                if not ok:
                    skips.append((sid, attr, e["key"], r["key"], why))
                    continue
                res, det = compare(e["value_type"], e, r)
                if res == "РАЗЛИЧНО":
                    proposals.append(_proposal("CROSS_EST_RD", "discrepancy", e, [e, r], skey, attr,
                                               f"«{attr}»: смета «{e['value_raw']}» ({_loc(e)}) ≠ РД «{r['value_raw']}» ({_loc(r)}). {det}".strip(),
                                               audience="внутреннее", ctx=r["lineage_key"]))
        if not refs and not by["документ_качества"] and len(by["ИД"]) > 1:
            proposals += _id_internal(by["ИД"], skey, attr, skips, sid)
    with store.tx("crosscheck", actor):
        rid = new_run(store, "crosscheck", actor, scope=scope_for(store, RULES))
        for sid, attr, a, b, why in skips:
            store.insert("xskip", {"id": store.next_id("xskip", "XS-", 6), "run_id": rid, "subject_id": sid,
                                   "attribute": attr, "fact_a": a, "fact_b": b, "reason": why})
        for sid, attr, groups_ in conflicts:
            store.insert("conflict", {"id": store.next_id("conflict", "CF-", 5), "run_id": rid, "subject_id": sid,
                                      "attribute": attr, "groups_json": _j(groups_)})
    return rid, proposals, {"предложений": len(proposals), "конфликтов": len(conflicts), "пар_не_сравнивалось": len(skips)}


def _vs_reference(store, f, refs, rule, what, skey, attr, skips, changes_weak, sid):
    out = []
    diffs, eqs, unk = [], [], []
    for r in refs:
        ok, why = comparable(f, r)
        if not ok:
            skips.append((sid, attr, f["key"], r["key"], why))
            continue
        res, det = compare(f["value_type"], f, r)
        (eqs if res == "РАВНО" else diffs if res == "РАЗЛИЧНО" else unk).append((r, det, res))
    ref_conflict = []
    for a, b in combinations([r for r, _, _ in diffs + eqs], 2):
        if comparable(a, b)[0] and compare(a["value_type"], a, b)[0] == "РАЗЛИЧНО":
            ref_conflict.append((a, b))
    if diffs and not eqs and ref_conflict:
        a, b = ref_conflict[0]
        out.append(_proposal(rule + "_Q", "question", f, [f, a, b], skey, attr,
                             f"«{attr}»: «{f['value_raw']}» ({_loc(f)}) не совпадает ни с одним значением; эталонные "
                             f"источники противоречат друг другу: «{a['value_raw']}» ({_loc(a)}) и «{b['value_raw']}» ({_loc(b)})",
                             question="Какое значение эталонного источника действует? Расхождение не может быть "
                                      "подтверждено, пока эталон противоречив", ctx="противоречие_эталона"))
        return out
    if diffs and not eqs:
        r0 = diffs[0][0]
        notes = []
        qs = []
        if rule == "CROSS_RD":
            for it in approval_items(store, sid, attr):
                if it["decision"] in ("согласовано", "согласовано_с_условием") and it["value_norm"] == f["value_norm"]:
                    notes.append(f"значение соответствует согласованию {it['approval_number'] or it['approval_key']} "
                                 f"п. {it['item_no']} ({it['decision']}{'; условие: ' + it['condition_text'] if it['condition_text'] else ''}); "
                                 f"внесение в РД: {it['in_rd']}. Различие с РД остаётся фактом; вывод о нарушении не делается")
                    if it["in_rd"] != "да":
                        qs.append(_proposal("Q_RD_CHANGE", "question", f, [f], skey, attr,
                                            f"Изменение «{attr}» согласовано ({it['approval_number'] or it['approval_key']} п. {it['item_no']}), "
                                            f"внесение в РД не подтверждено",
                                            question="Внесено ли согласованное изменение в РД (номер изменения, лист)?",
                                            ctx=it["approval_key"] + "|" + it["item_no"]))
            for c in changes_weak:
                if c["value_norm"] == f["value_norm"]:
                    notes.append(f"совпадает с изменением РД {_loc(c)}, применимость которого не подтверждена (B<3)")
        det = "; ".join(d for _, d, _ in diffs if d)
        out.append(_proposal(rule, "discrepancy", f, [f] + [r for r, _, _ in diffs], skey, attr,
                             f"«{attr}»: в {_loc(f)} «{f['value_raw']}», {what} — «{r0['value_raw']}» ({_loc(r0)})"
                             + (f". {det}" if det else ""),
                             fix_text=(f"Привести «{f['value_raw']}» в соответствие с {what} («{r0['value_raw']}», {_loc(r0)}) "
                                       f"либо представить основание отличия"),
                             fix_values=[r0["id"]], notes=notes))
        out += qs
    elif unk and not eqs and not diffs:
        r0, det, res = unk[0]
        out.append(_proposal(rule + "_Q", "question", f, [f, r0], skey, attr,
                             f"«{attr}»: «{f['value_raw']}» ({_loc(f)}) и «{r0['value_raw']}» ({_loc(r0)}) — сравнение невозможно: {det}",
                             question="Уточнить соответствие значений (" + det + ")", ctx=r0["lineage_key"]))
    return out


def _id_internal(fs, skey, attr, skips, sid):
    diff_pairs, unk = [], []
    for a, b in combinations(fs, 2):
        ok, why = comparable(a, b)
        if not ok:
            skips.append((sid, attr, a["key"], b["key"], why))
            continue
        res, det = compare(a["value_type"], a, b)
        if res == "РАЗЛИЧНО":
            diff_pairs.append((a, b))
        elif res in ("НЕИЗВЕСТНО", "НЕСОПОСТАВИМО"):
            unk.append((a, b, det))
    out = []
    if diff_pairs:
        inv = sorted({f["id"]: f for p in diff_pairs for f in p}.values(), key=lambda x: x["key"])
        listing = "; ".join(f"«{f['value_raw']}» ({_loc(f)})" for f in inv)
        out.append(_proposal("CROSS_ID", "discrepancy", None, inv, skey, attr,
                             f"Документы ИД противоречат друг другу по «{attr}»: {listing}",
                             fix_text="Установить фактическое значение и привести документы в соответствие",
                             lineages=[f["lineage_key"] for f in inv], field=""))
    elif unk:
        a, b, det = unk[0]
        out.append(_proposal("CROSS_ID_Q", "question", None, [a, b], skey, attr,
                             f"«{attr}»: «{a['value_raw']}» ({_loc(a)}) и «{b['value_raw']}» ({_loc(b)}) — {det}",
                             question="Уточнить соответствие значений", lineages=[a["lineage_key"], b["lineage_key"]],
                             field=""))
    return out


def scope_for(store, rules):
    """Область прогона: какие правила и какие документы (текущие версии) проверялись — для вывода «устранено»."""
    lins = [r["lineage_key"] for r in store.q("SELECT lineage_key FROM document WHERE current_dv IS NOT NULL")]
    return {"rules": list(rules), "lineages": sorted(lins)}
