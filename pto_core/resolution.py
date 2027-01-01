"""Доказательство устранения замечания (P0.1-FIX3, дефект A01).

Отсутствие повторного предложения детектора НЕ означает исправления. Прежде чем поставить «устранено»
(«не_воспроизводится» — для той же версии документа), ядро само повторно проверяет причину замечания по
текущим версиям документов:
  УСТРАНЕНО     — проверяемое поле прочитано надёжно (F ≥ 2) и сравнение с текущими эталонными фактами (F ≥ 2)
                  даёт РАВНО по всем сопоставимым парам; для текстового правила — правило, повторно применённое
                  к надёжно прочитанному тексту поля, не срабатывает;
  СОХРАНЯЕТСЯ   — повторная проверка подтверждает прежнюю ошибку (детектор её пропустил);
  НЕ_ПРОЧИТАНО  — поле в текущей версии не прочитано надёжно;
  НЕ_ДОКАЗАНО   — устранение нельзя ни доказать, ни опровергнуть (эталон противоречив или ненадёжен,
                  сравнение невозможно, вид замечания ядром не перепроверяется — предложения агентов, вопросы)."""
from itertools import combinations
from .crosscheck import comparable
from .normalize import compare, raw_spelling_diffs
from .facts import active_facts, fields_compatible
from .basis import basis_level, approval_items
from . import rules as R

RELIABLE_F = 2
APPROVED_DECISIONS = ("согласовано", "согласовано_с_условием")
REF_LAYERS = {"CROSS_RD": ("РД",), "CROSS_RD_Q": ("РД",), "CROSS_QD": ("документ_качества",),
              "CROSS_QD_Q": ("документ_качества",), "CROSS_EST": ("смета",), "RAW_SPELLING": ("РД", "документ_качества")}


def _refs(facts, layers, subj, attr, store):
    sel = [f for f in facts if f["subject_key"] == subj and f["attribute"] == attr]
    if "РД" in layers:
        ch = [f for f in sel if f["layer"] == "изменение_РД" and basis_level(store, f["basis_id"]) >= 3]
        rd = ch or [f for f in sel if f["layer"] == "РД"]
        other = [f for f in sel if f["layer"] in layers and f["layer"] != "РД"]
        return rd + other
    return [f for f in sel if f["layer"] in layers]


def _compare_all(targets, refs):
    """-> УСТРАНЕНО | СОХРАНЯЕТСЯ | НЕ_ДОКАЗАНО, пояснение."""
    if any(r["F"] < RELIABLE_F for r in refs):
        return "НЕ_ДОКАЗАНО", "эталонный факт прочитан ненадёжно (F < 2)"
    pairs = [(t, r) for t in targets for r in refs if comparable(t, r)[0]]
    if not pairs:
        return "НЕ_ДОКАЗАНО", "нет сопоставимых эталонных фактов для повторной проверки"
    res = {compare(t["value_type"], t, r)[0] for t, r in pairs}
    for a, b in combinations(refs, 2):
        if comparable(a, b)[0] and compare(a["value_type"], a, b)[0] == "РАЗЛИЧНО":
            return "НЕ_ДОКАЗАНО", "эталонные источники противоречат друг другу"
    if res == {"РАВНО"}:
        return "УСТРАНЕНО", "значение совпадает с эталоном: " + "; ".join(
            f"«{t['value_raw']}» = «{r['value_raw']}» ({r['lineage_key']})" for t, r in pairs)
    if "РАЗЛИЧНО" in res:
        return "СОХРАНЯЕТСЯ", "повторная проверка: значение по-прежнему отличается от эталона: " + "; ".join(
            f"«{t['value_raw']}» ≠ «{r['value_raw']}» ({r['lineage_key']})" for t, r in pairs
            if compare(t["value_type"], t, r)[0] == "РАЗЛИЧНО")
    return "НЕ_ДОКАЗАНО", "сравнение невозможно: " + ", ".join(sorted(res))


def verify(store, iss, anchor):
    rule = iss["rule"]
    if rule == "MX_ABSENT":
        from .matrix import verify_absent
        return verify_absent(store, anchor)
    if rule.startswith("XD_"):
        from .xdoc import verify_issue
        return verify_issue(store, iss)
    if rule.startswith(("AGENT_", "MANUAL_")):
        return "НЕ_ДОКАЗАНО", "предложение агента ядром не перепроверяется; закрывается решением инженера"
    facts = active_facts(store)
    subj_rows = {s["id"]: s["key"] for s in store.q("SELECT id, key FROM subject")}
    for f in facts:
        f["subject_key"] = subj_rows.get(f["subject_id"])
    lins, fld = anchor["lineages"], anchor.get("field", "")
    subj, attr = anchor.get("subject", ""), anchor.get("attribute", "")
    if rule in R.RULE_CODES:
        return _verify_text(store, rule, anchor)
    if rule == "Q_RD_CHANGE":
        srow = store.one("SELECT id FROM subject WHERE key=?", (subj,))
        items = approval_items(store, srow["id"], attr) if srow else []
        # только действующие согласованные пункты; all() по пустому списку истинно — поэтому проверка пустоты явная
        approved = [it for it in items if it["decision"] in APPROVED_DECISIONS]
        if not approved:
            return "НЕ_ДОКАЗАНО", ("действующих согласованных пунктов нет (отказано, отложено или неизвестно) — "
                                   "основание вопроса требует повторной проверки")
        if all(it["in_rd"] == "да" for it in approved):
            return "УСТРАНЕНО", "внесение согласованного изменения в РД подтверждено по всем действующим пунктам: " + \
                ", ".join(f"{it['approval_number'] or it['approval_key']} п. {it['item_no']}" for it in approved)
        return "СОХРАНЯЕТСЯ", "внесение изменения в РД не подтверждено: " + ", ".join(
            f"{it['approval_number'] or it['approval_key']} п. {it['item_no']} (в РД: {it['in_rd']})"
            for it in approved if it["in_rd"] != "да")
    if rule in ("CROSS_ID", "CROSS_RD_INTERNAL"):
        layer = "ИД" if rule == "CROSS_ID" else "РД"
        sel = [f for f in facts if f["subject_key"] == subj and f["attribute"] == attr and f["layer"] == layer
               and (rule != "CROSS_ID" or f["lineage_key"] in lins)]
        if len(sel) < 2 or any(f["F"] < RELIABLE_F for f in sel):
            return "НЕ_ПРОЧИТАНО", "значения прочитаны ненадёжно или не все"
        res = {compare(a["value_type"], a, b)[0] for a, b in combinations(sel, 2) if comparable(a, b)[0]}
        if res == {"РАВНО"}:
            return "УСТРАНЕНО", "значения документов теперь совпадают"
        return ("СОХРАНЯЕТСЯ", "значения по-прежнему различаются") if "РАЗЛИЧНО" in res else \
            ("НЕ_ДОКАЗАНО", "сравнение невозможно")
    if rule == "CROSS_EST_RD":
        targets = [f for f in facts if f["subject_key"] == subj and f["attribute"] == attr and f["layer"] == "смета"
                   and f["lineage_key"] in lins and f["F"] >= RELIABLE_F]
        layers = ("РД",)
    else:
        layers = REF_LAYERS.get(rule)
        if not layers:
            return "НЕ_ДОКАЗАНО", f"для правила {rule} повторная проверка ядром не определена"
        targets = [f for f in facts if f["subject_key"] == subj and f["attribute"] == attr and f["lineage_key"] in lins
                   and fields_compatible(fld, f["field_path"]) and f["F"] >= RELIABLE_F]
    if not targets:
        return "НЕ_ПРОЧИТАНО", "проверяемое поле в текущей версии не прочитано надёжно (нужно F ≥ 2)"
    refs = [r for r in _refs(facts, layers, subj, attr, store) if r["lineage_key"] not in lins]
    if rule == "RAW_SPELLING":
        st, why = _compare_all(targets, refs)
        if st != "УСТРАНЕНО":
            return st, why
        bad = [(t, r) for t in targets for r in refs if comparable(t, r)[0] and raw_spelling_diffs(t["value_raw"], r["value_raw"])]
        if bad:
            return "СОХРАНЯЕТСЯ", "написание по-прежнему отличается от первоисточника"
        return "УСТРАНЕНО", "написание совпадает с первоисточником"
    st, why = _compare_all(targets, refs)
    if rule.endswith("_Q") and st == "СОХРАНЯЕТСЯ":
        return "НЕ_ДОКАЗАНО", "сравнение стало возможным, значения различаются — вопрос заменяется расхождением"
    return st, why


def _verify_text(store, rule_code, anchor):
    rule = next(r for r in R.RULES if r.code == rule_code)
    fld = anchor.get("field", "")
    blocks = store.q("SELECT tb.* FROM text_block tb JOIN docversion dv ON dv.id=tb.docversion_id "
                     "JOIN document d ON d.id=dv.document_id WHERE d.current_dv=tb.docversion_id AND d.lineage_key=? "
                     "AND (tb.field_path=? OR (tb.field_path='' AND tb.zone=?))", (anchor["lineages"][0], fld, fld))
    blocks = [b for b in blocks if b["F"] >= RELIABLE_F and b["method"] in rule.methods]
    if not blocks:
        return "НЕ_ПРОЧИТАНО", "текст поля в текущей версии не прочитан надёжно методом, пригодным для правила"
    exc = R.load_exceptions()
    ctx0 = anchor.get("ctx", "").rsplit("#", 1)[0]
    from .normalize import norm_text
    hits = []
    for b in blocks:
        for a, _, _, _ in R.find(rule, b["text_raw"], exc):
            hits.append(norm_text(b["text_raw"][max(0, a - 40):a])[-30:])
    if not hits:
        return "УСТРАНЕНО", "правило повторно применено к тексту поля — срабатываний нет"
    if ctx0 in hits:
        return "СОХРАНЯЕТСЯ", "правило повторно срабатывает в том же месте"
    return "НЕ_ДОКАЗАНО", "правило срабатывает в поле в другом месте — требуется сопоставление"
