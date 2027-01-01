"""Основания (ось B), редакции нормативов и согласования.

Ось B: B0 — не определено; B1 — известен реквизит; B2 — цитата пункта подтверждена источником; B3 — применимость
подтверждена инженером.
P0.2.2: нормативное основание (вид из NORM_KINDS) получает уровень ТОЛЬКО из нормативного реестра (norms.py):
основание ссылается на пункт реестра (norm, part, clause), даты работ/оформления (dates) и область (scope), а B
вычисляется ядром при каждом обращении (basis_level). Заявленные B, quote, confirmed_by у нормативного основания
уровень не повышают: без пункта реестра — не выше B1 («только по названию документа»).
Ненормативные основания (договор, РД, изменение РД) — по правилу P0.1: заявленный уровень понижается без цитаты
(B2) и без подтверждения применимости участником с действующей ролью инженера (B3)."""
import json
from .util import PtoError, parse_date
from .facts import subject_id, attr_props, vocab_map
from .normalize import normalize_value
from .intake import current_dv

DECISIONS = ("согласовано", "согласовано_с_условием", "отказано", "отложено", "неизвестно")
IN_RD = ("да", "нет", "неизвестно")


NORM_KINDS = ("норматив", "закон", "кодекс", "приказ", "постановление", "ГОСТ", "ГОСТ Р", "СП", "СНиП", "ПУЭ",
              "письмо", "правила")


def capped_B(b):
    lvl = int(b.get("B", 1))
    notes = []
    if lvl >= 2 and not (b.get("quote") or "").strip():
        lvl = 1
        notes.append("нет цитаты пункта — не выше B1")
    if lvl >= 3 and not (b.get("confirmed_by") or "").strip():
        lvl = 2
        notes.append("применимость не подтверждена человеком — не выше B2")
    return max(0, min(lvl, 3)), notes


def add_basis(store, b):
    from . import norms as N
    from .roles import role_of
    if not b.get("key"):
        raise PtoError("основание без key")
    if store.one("SELECT id FROM basis WHERE key=?", (b["key"],)):
        raise PtoError(f"основание «{b['key']}» уже загружено")
    cid, dates = None, []
    if b.get("norm"):
        cid = N.clause_id(store, b["norm"], b.get("part", ""), b.get("clause"))
        dates = list(b.get("dates", []))
        r = N.clause_level(store, cid, dates, b.get("scope", ""))
        lvl, notes, quote = r["B"], r["notes"], (r["version"] or {}).get("text") or ""
        # цитата и условия, на которых основан вывод, — внутри текста пункта выбранной редакции (Н01)
        for frag in [b.get("quote")] + list(b.get("conditions", [])):
            if frag and N.norm_ws(frag) not in N.norm_ws(quote):
                raise PtoError(f"основание {b['key']}: «{frag}» нет в тексте пункта выбранной редакции — "
                               f"вывод не может опираться на отсутствующее условие")
        if b.get("conditions"):
            notes = notes + ["условия вывода в тексте пункта: " + "; ".join(b["conditions"])]
        for u in r["uncertainties"]:
            N.unc(store, f"основание {b['key']}", "редакция_не_установлена" if r["status"] != "ОДНОЗНАЧНО"
                  else "текст_не_проверен", u)
    else:
        lvl, notes = capped_B(b)
        quote = b.get("quote", "")
        if b.get("kind") in NORM_KINDS and lvl > 1:
            lvl, notes = 1, notes + ["нормативное основание без пункта нормативного реестра — только реквизиты (B1)"]
        if lvl >= 3 and role_of(store, b.get("confirmed_by")) != "engineer":
            lvl, notes = 2, notes + [f"применимость подтвердил «{b.get('confirmed_by')}» без действующей роли инженера"]
    bid = store.next_id("basis", "BAS-")
    appl = b.get("applicability", "")
    if b.get("confirmed_by") and not cid:
        appl = f"{appl} (подтвердил: {b['confirmed_by']})".strip()
    store.insert("basis", {"id": bid, "key": b["key"], "kind": b.get("kind", ""), "ref": b.get("ref", ""),
                           "title": b.get("title", ""), "B": lvl, "quote": quote,
                           "applicability": appl + ("; " + "; ".join(notes) if notes else ""),
                           "norm_clause_id": cid, "dates_json": json.dumps(dates, ensure_ascii=False) if cid else None,
                           "scope": b.get("scope", "") if cid else None})
    for ed in b.get("editions", []):
        elvl, _ = capped_B({**ed, "confirmed_by": b.get("confirmed_by")})
        for k in ("valid_from", "valid_to"):
            if ed.get(k):
                d, err = parse_date(ed[k])
                if err:
                    raise PtoError(f"основание {b['key']}, редакция {ed.get('label')}: {err}")
        store.insert("basis_edition", {"id": store.next_id("basis_edition", "ED-"), "basis_id": bid,
                                       "label": ed.get("label", ""), "valid_from": _iso(ed.get("valid_from")),
                                       "valid_to": _iso(ed.get("valid_to")), "B": elvl, "quote": ed.get("quote", "")})
    return bid


def _iso(v):
    if not v:
        return ""
    d, _ = parse_date(v)
    return d.isoformat() if d else ""


def select_edition(store, basis_key, dates):
    """Редакция норматива по датам (работы и оформления). -> (edition | None, статус, пояснение).
    Статусы: ОДНОЗНАЧНО | ВОПРОС_РЕДАКЦИЯ_НЕОДНОЗНАЧНА | ВОПРОС_РЕДАКЦИЯ_НЕ_УСТАНОВЛЕНА | НЕТ_РЕДАКЦИЙ."""
    b = store.one("SELECT * FROM basis WHERE key=?", (basis_key,))
    if not b:
        raise PtoError(f"основание «{basis_key}» не найдено")
    eds = store.q("SELECT * FROM basis_edition WHERE basis_id=? ORDER BY valid_from", (b["id"],))
    if not eds:
        return None, "НЕТ_РЕДАКЦИЙ", "для основания редакции не заданы"
    chosen = {}
    for raw in dates:
        d, err = parse_date(raw)
        if err or d is None:
            return None, "ВОПРОС_РЕДАКЦИЯ_НЕ_УСТАНОВЛЕНА", f"дата «{raw}» не распознана"
        iso = d.isoformat()
        hit = [e for e in eds if (not e["valid_from"] or e["valid_from"] <= iso) and (not e["valid_to"] or iso <= e["valid_to"])]
        if len(hit) != 1:
            return None, "ВОПРОС_РЕДАКЦИЯ_НЕ_УСТАНОВЛЕНА", f"на дату {raw} действующих редакций: {len(hit)}"
        chosen[raw] = hit[0]
    labels = {e["id"] for e in chosen.values()}
    if len(labels) > 1:
        return None, "ВОПРОС_РЕДАКЦИЯ_НЕОДНОЗНАЧНА", "даты относятся к разным редакциям: " + ", ".join(
            f"{k} → {v['label']}" for k, v in chosen.items())
    e = next(iter(chosen.values()))
    return e, "ОДНОЗНАЧНО", e["label"]


def add_approval(store, a):
    if store.one("SELECT id FROM approval WHERE key=?", (a["key"],)):
        raise PtoError(f"согласование «{a['key']}» уже загружено")
    dv = current_dv(store, a["doc"], a.get("vno")) if a.get("doc") else None
    aid = store.next_id("approval", "APR-")
    store.insert("approval", {"id": aid, "key": a["key"], "docversion_id": dv, "number_raw": a.get("number_raw", ""),
                              "date": a.get("date", ""), "signatory": a.get("signatory", "полномочия не проверены")})
    vm = vocab_map(store)
    for it in a.get("items", []):
        if it.get("decision") not in DECISIONS:
            raise PtoError(f"согласование {a['key']} п.{it.get('item_no')}: решение «{it.get('decision')}» "
                           f"(допустимо: {', '.join(DECISIONS)})")
        in_rd = it.get("in_rd", "неизвестно")
        if in_rd not in IN_RD:
            raise PtoError(f"согласование {a['key']} п.{it.get('item_no')}: in_rd «{in_rd}»")
        vtype, _, _ = attr_props(it.get("attribute", ""), it.get("value_type"))
        vn = normalize_value(vtype, it["value_raw"], it.get("unit_raw"), vm, it.get("attribute"))["value_norm"] \
            if it.get("value_raw") else None
        store.insert("approval_item", {"id": store.next_id("approval_item", "API-"), "approval_id": aid,
                                       "item_no": str(it.get("item_no", "")),
                                       "subject_id": subject_id(store, it["subject"]) if it.get("subject") else None,
                                       "attribute": it.get("attribute", ""), "decision": it["decision"],
                                       "condition_text": it.get("condition_text", ""),
                                       "value_raw": it.get("value_raw", ""), "value_norm": vn, "in_rd": in_rd})
    return aid


def set_approval_scope(store, s):
    """Полнота реестра согласований по объекту: «полный» только при указании, кто подтвердил."""
    from .roles import role_of
    sid = subject_id(store, s["subject"])
    if s.get("complete") and s.get("confirmed_by") and role_of(store, s["confirmed_by"]) != "engineer":
        raise PtoError(f"полноту реестра согласований по «{s['subject']}» подтверждает только участник с ролью "
                       f"инженера; «{s['confirmed_by']}» — {role_of(store, s['confirmed_by']) or 'роль не назначена'}")
    complete = 1 if (s.get("complete") and s.get("confirmed_by")) else 0
    ex = store.get("approval_scope", sid)
    row = {"subject_id": sid, "complete": complete, "confirmed_by": s.get("confirmed_by", ""),
           "confirmed_date": s.get("confirmed_date", "")}
    if ex:
        store.update("approval_scope", sid, row)
    else:
        store.insert("approval_scope", {"id": sid, **row})
    return complete


def approvals_complete(store, subject_id_):
    r = store.get("approval_scope", subject_id_)
    return bool(r and r["complete"])


def approval_items(store, subject_id_, attribute):
    return store.q("SELECT ai.*, a.key AS approval_key, a.number_raw AS approval_number FROM approval_item ai "
                   "JOIN approval a ON a.id=ai.approval_id WHERE ai.subject_id=? AND ai.attribute=?",
                   (subject_id_, attribute))


def basis_level(store, basis_id):
    """Уровень основания. Нормативное основание с пунктом реестра — вычисляется заново (редакция по датам,
    подтверждённость текста, применимость, действующая роль подтвердившего)."""
    if not basis_id:
        return 0
    b = store.get("basis", basis_id)
    if not b:
        return 0
    if b.get("norm_clause_id"):
        from .norms import clause_level
        return clause_level(store, b["norm_clause_id"], json.loads(b["dates_json"] or "[]"), b["scope"] or "")["B"]
    return int(b["B"])
