"""Замечания (Issue) и наблюдения (Observation); стабильные ID.

Issue — постоянное замечание с ID «<префикс>-0001». Observation — его наблюдение в конкретном прогоне.
Якорь замечания: правило + документы (lineage) + поле + объект + характеристика + контекст. В якоре НЕТ значения
и НЕТ номера страницы: исправление значения, новая версия документа и перестановка страниц не меняют ID.
Сопоставление нового наблюдения:
  1) точное совпадение якоря — то же замечание (через объединения merged_into);
  2) нет точного, но есть замечания с тем же «ослабленным» якорем (без поля и контекста) — временный ID
     «<префикс>-Q-0001» и очередь ручного сопоставления; в 02 не выдаётся до решения;
  3) иначе — новое замечание.
После прогона замечания в его области, которые больше не выявлены: «устранено» (документ получил новую версию)
или «не_воспроизводится» (та же версия документа — изменились факты или правила). Ничего не удаляется.
ID никогда не переиспользуются; объединения и разделения записываются, старые ID остаются псевдонимами.
Права (P0.2.1, проверяет ядро): Review — только критик; Decision, сопоставление, объединение, разделение и
пересчёт уровней — только инженер; предложения — агент или инженер."""
import json
from .util import PtoError, canon
from .gates import evaluate, material_fp, fix_fp
from .intake import dv_info
from .roles import require

STATUSES = ("открыто", "требует_сопоставления", "требует_повторной_проверки", "устранено", "не_воспроизводится",
            "снято", "объединено")
DECISIONS = ("ПОДТВЕРЖДЕНО", "ОТКЛОНЕНО", "ИСПРАВЛЕНО", "СОГЛАСОВАНО")
VERDICTS = ("НЕ_ОПРОВЕРГНУТО", "ОПРОВЕРГНУТО", "СПОРНО")


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def anchor_keys(anchor):
    a = {k: anchor.get(k, "") for k in ("rule", "lineages", "field", "subject", "attribute", "ctx")}
    a["lineages"] = sorted(a["lineages"] or [])
    relaxed = {k: a[k] for k in ("rule", "lineages", "subject", "attribute")}
    return canon(a), canon(relaxed), a


def resolve_id(store, issue_id):
    """ID или псевдоним -> действующая запись (по цепочке объединений)."""
    iss = store.get("issue", issue_id)
    if not iss:
        al = store.get("issue_alias", issue_id)
        if not al:
            raise PtoError(f"замечание «{issue_id}» не найдено")
        iss = store.get("issue", al["issue_id"])
    seen = set()
    while iss["merged_into"]:
        if iss["id"] in seen:
            raise PtoError(f"цикл объединения замечаний: {iss['id']}")
        seen.add(iss["id"])
        iss = store.get("issue", iss["merged_into"])
    return iss


def _hist(store, iid, run_id, field, old, new, reason):
    if str(old) == str(new):
        return
    store.insert("issue_history", {"id": store.next_id("issue_history", "H-", 6), "issue_id": iid, "run_id": run_id,
                                   "field": field, "old": None if old is None else str(old), "new": str(new),
                                   "reason": reason})


def _fields_from(p, klass, reasons):
    q = p.get("question") or ""
    if klass == "ВОПРОС" and not q:
        q = "Уточнить: " + p.get("title", "")
    return {"klass_proposed": p.get("klass_proposed") or {"discrepancy": "РАСХОЖДЕНИЕ", "violation": "НАРУШЕНИЕ",
                                                           "editorial": "РЕДАКЦИОННОЕ", "absence": "НАРУШЕНИЕ",
                                                           "missing_doc": "НАРУШЕНИЕ",
                                                           "question": "ВОПРОС"}.get(p["kind"], ""),
            "klass": klass, "reasons_json": _j(reasons), "title": p.get("title", ""), "question": q,
            "fix_text": p.get("fix_text", ""), "fix_values_json": _j(p.get("fix_values", [])),
            "basis_id": p.get("basis_id"), "conclusion": p.get("conclusion", ""),
            "priority": p.get("priority", "техническое"), "audience": p.get("audience", "подрядчик"),
            "series_key": p.get("series_key", ""), "fact_ids_json": _j(p.get("facts", [])),
            "evidence_ids_json": _j(p.get("evidence", []))}


def process(store, run_id, proposals, scope, actor="система"):
    """Зарегистрировать наблюдения прогона. -> сводка."""
    prefix = store.meta("prefix")
    stats = {"новых": 0, "сопоставлено": 0, "в_очередь": 0, "отклонено": 0, "повторно_открыто": 0,
             "устранено": 0, "не_воспроизводится": 0, "требует_повторной_проверки": 0}
    observed = set()
    with store.tx("findings.process", actor):
        for p in proposals:
            akey, rkey, anchor = anchor_keys(p["anchor"])
            exact = store.q("SELECT id FROM issue WHERE anchor_key=? AND status!='объединено'", (akey,))
            target_ids = {resolve_id(store, r["id"])["id"] for r in
                          store.q("SELECT id FROM issue WHERE anchor_key=?", (akey,))}
            iid = None
            if len(target_ids) == 1:
                iid = next(iter(target_ids))
            elif len(target_ids) > 1 or len(exact) > 1:
                iid = None  # неоднозначно: в очередь с кандидатами
            klass, reasons = evaluate(store, p, iid)
            if klass == "ОТКЛОНЕНО":
                store.insert("rejected", {"id": store.next_id("rejected", "REJ-", 5), "run_id": run_id,
                                          "anchor_json": _j(anchor), "reason": "; ".join(reasons),
                                          "proposal_json": _j(p)})
                stats["отклонено"] += 1
                continue
            fields = _fields_from(p, klass, reasons)
            oid = store.next_id("observation", "OBS-", 6)
            if iid:
                iss = store.get("issue", iid)
                upd = dict(fields)
                upd.update({"updated_run": run_id, "last_obs": oid})
                if iss["status"] in ("устранено", "не_воспроизводится", "требует_повторной_проверки"):
                    upd["status"] = "открыто"
                    _hist(store, iid, run_id, "status", iss["status"], "открыто", "повторно выявлено")
                    stats["повторно_открыто"] += 1
                _hist(store, iid, run_id, "klass", iss["klass"], klass, "; ".join(reasons) or "пересчёт ворот")
                store.update("issue", iid, upd)
                stats["сопоставлено"] += 1
            else:
                cands = sorted({resolve_id(store, r["id"])["id"] for r in
                                store.q("SELECT id FROM issue WHERE relaxed_key=? AND status!='объединено'", (rkey,))}
                               - observed) if len(target_ids) <= 1 else sorted(target_ids)
                cands = [c for c in cands if c not in observed]
                provisional = bool(cands) or len(target_ids) > 1
                iid = (store.next_id("issue_q", f"{prefix}-Q-") if provisional else store.next_id("issue", f"{prefix}-"))
                store.insert("issue", {"id": iid, "anchor_key": akey, "relaxed_key": rkey, "anchor_json": _j(anchor),
                                       "rule": p["rule"], "kind": p["kind"],
                                       "status": "требует_сопоставления" if provisional else "открыто",
                                       "provisional": 1 if provisional else 0, "merged_into": None,
                                       "created_run": run_id, "updated_run": run_id, "last_obs": oid, **fields})
                _hist(store, iid, run_id, "status", None, "требует_сопоставления" if provisional else "открыто",
                      "создано")
                if provisional:
                    store.insert("match_queue", {"id": store.next_id("match_queue", "MQ-"), "obs_id": oid,
                                                 "provisional_issue": iid, "candidates_json": _j(cands),
                                                 "state": "ожидает", "resolution": ""})
                    stats["в_очередь"] += 1
                else:
                    stats["новых"] += 1
            fp = material_fp(store, p)
            store.insert("observation", {"id": oid, "issue_id": iid, "run_id": run_id,
                                         "docversions_json": _j(p.get("docversions", [])),
                                         "fact_ids_json": _j(p.get("facts", [])),
                                         "evidence_ids_json": _j(p.get("evidence", [])),
                                         "snapshot_json": _j({"proposal": p, "anchor": anchor}), "material_fp": fp,
                                         "fix_fp": fix_fp(store, p)})
            _note_stale_decisions(store, iid, run_id, fp, fix_fp(store, p))
            observed.add(iid)
        # не выявленные в области прогона: отсутствие предложения детектора НЕ означает исправления (A01) —
        # ядро повторно проверяет причину замечания по текущим версиям (resolution.verify)
        from .resolution import verify
        rules = set(scope.get("rules", []))
        lins = set(scope.get("lineages", []))
        if rules:
            for iss in store.q("SELECT * FROM issue WHERE status IN ('открыто','требует_повторной_проверки')"):
                if iss["id"] in observed or iss["rule"] not in rules:
                    continue
                anchor = json.loads(iss["anchor_json"])
                if not set(anchor["lineages"]) <= lins:
                    continue
                last = store.get("observation", iss["last_obs"])
                old_dvs = json.loads(last["docversions_json"]) if last else []
                changed = [dv_info(store, dv) for dv in old_dvs if dv_info(store, dv)["current_dv"] != dv]
                verdict, why = verify(store, iss, anchor)
                if verdict == "УСТРАНЕНО":
                    st = "устранено" if changed else "не_воспроизводится"
                    why = ("в новой версии документа: " if changed else "в той же версии документа: ") + why
                elif verdict == "НЕ_ДОКАЗАНО":
                    st = "требует_повторной_проверки"
                else:  # СОХРАНЯЕТСЯ, НЕ_ПРОЧИТАНО — замечание остаётся открытым
                    st = "открыто"
                    why = ("детектор не выдал наблюдение, но повторная проверка ядром подтверждает: " + why
                           if verdict == "СОХРАНЯЕТСЯ" else
                           why + "; замечание остаётся открытым до надёжной проверки исправления")
                    field = "проверка_новой_версии" if changed else "повторная_проверка"
                    if not store.one("SELECT id FROM issue_history WHERE issue_id=? AND reason=?", (iss["id"], why)):
                        _hist(store, iss["id"], run_id, field, "", verdict, why)
                if st != iss["status"]:
                    store.update("issue", iss["id"], {"status": st, "updated_run": run_id})
                    _hist(store, iss["id"], run_id, "status", iss["status"], st, why)
                    stats[st] = stats.get(st, 0) + 1
        store.update("run", run_id, {"result_json": _j(stats)})
    return stats


RELIABLE_F = 2  # минимальный уровень чтения поля новой версии, при котором замечание можно считать устранённым


def field_checked(store, dv, anchor):
    """Проверено ли НАДЁЖНО (F ≥ 2) в версии документа dv то поле, к которому относится замечание.
    Одно чтение (F1, например только OCR) исправление не подтверждает (дефект D04)."""
    fld, subj, attr = anchor.get("field", ""), anchor.get("subject", ""), anchor.get("attribute", "")
    sql = ("SELECT f.id FROM fact f LEFT JOIN subject s ON s.id=f.subject_id WHERE f.docversion_id=? "
           f"AND f.F >= {RELIABLE_F}")
    args = [dv]
    if fld:
        sql += " AND f.field_path=?"
        args.append(fld)
    if subj:
        sql += " AND s.key=?"
        args.append(subj)
    if attr:
        sql += " AND f.attribute=?"
        args.append(attr)
    if store.one(sql + " LIMIT 1", tuple(args)):
        return True
    if fld and not subj:
        return bool(store.one("SELECT id FROM text_block WHERE docversion_id=? AND (field_path=? OR zone=?) "
                              f"AND F >= {RELIABLE_F} LIMIT 1", (dv, fld, fld)))
    return False


def reevaluate(store, issue_id, run_id=None, reason="пересчёт"):
    iss = resolve_id(store, issue_id)
    obs = store.get("observation", iss["last_obs"])
    p = json.loads(obs["snapshot_json"])["proposal"]
    klass, reasons = evaluate(store, p, iss["id"])
    if klass == "ОТКЛОНЕНО":
        klass = "ВОПРОС"
        reasons = ["условие отклонения возникло после регистрации: " + "; ".join(reasons)]
    f = _fields_from(p, klass, reasons)
    _hist(store, iss["id"], run_id, "klass", iss["klass"], klass, reason)
    store.update("issue", iss["id"], {"klass": klass, "reasons_json": f["reasons_json"], "question": f["question"]})
    return klass


def _note_stale_decisions(store, iid, run_id, fp, ffp=None):
    """Новое наблюдение с иным материалом или исправлением: прежние Review/Decision к нему не применяются
    (полностью или в части исправления) — запись в истории."""
    for table, label in (("review", "проверка критиком"), ("decision", "решение инженера")):
        row = store.one(f"SELECT * FROM {table} WHERE issue_id=? ORDER BY id DESC LIMIT 1", (iid,))
        if row and row["material_fp"] != fp:
            note = f"{label} {row['id']} относится к прежней редакции наблюдения; к текущей не применяется"
            if not store.one("SELECT id FROM issue_history WHERE issue_id=? AND reason=?", (iid, note)):
                _hist(store, iid, run_id, "применимость_" + table, row["id"], "не применяется", note)
        elif row and ffp is not None and row["fix_fp"] != ffp:
            note = (f"{label} {row['id']} подтверждает факты, но не текущее исправление (исправление изменено); "
                    f"нужна повторная проверка исправления")
            if not store.one("SELECT id FROM issue_history WHERE issue_id=? AND reason=?", (iid, note)):
                _hist(store, iid, run_id, "применимость_исправления_" + table, row["id"], "не применяется", note)


def _bind(store, iss, actor, what):
    """-> (obs_id, material_fp) текущего наблюдения; проверяющий не может быть автором предложения."""
    obs = store.get("observation", iss["last_obs"]) if iss["last_obs"] else None
    if not obs:
        raise PtoError(f"у замечания {iss['id']} нет наблюдения")
    run = store.get("run", obs["run_id"])
    if run and run["actor"] == actor:
        raise PtoError(f"{what}: «{actor}» — автор этого наблюдения; самопроверка не принимается")
    p = json.loads(obs["snapshot_json"])["proposal"]
    return obs["id"], material_fp(store, p), fix_fp(store, p)


def review(store, issue_id, actor, verdict, reason):
    if verdict not in VERDICTS:
        raise PtoError(f"вердикт «{verdict}» (допустимо: {', '.join(VERDICTS)})")
    if not (reason or "").strip():
        raise PtoError("вердикт критика без обоснования не принимается")
    require(store, actor, ("critic",), "Review")
    with store.tx("review", actor):
        iss = resolve_id(store, issue_id)
        obs_id, fp, ffp = _bind(store, iss, actor, "Review")
        store.insert("review", {"id": store.next_id("review", "RV-", 5), "issue_id": iss["id"], "actor": actor,
                                "verdict": verdict, "reason": reason, "run_id": None, "obs_id": obs_id,
                                "material_fp": fp, "fix_fp": ffp})
        k = reevaluate(store, iss["id"], reason=f"критик: {verdict}")
    return iss["id"], k


def decide(store, issue_id, actor, action, reason, date):
    if action not in DECISIONS:
        raise PtoError(f"решение «{action}» (допустимо: {', '.join(DECISIONS)})")
    require(store, actor, ("engineer",), "Decision")
    with store.tx("decision", actor):
        iss = resolve_id(store, issue_id)
        obs_id, fp, ffp = _bind(store, iss, actor, "Decision")
        store.insert("decision", {"id": store.next_id("decision", "DC-", 5), "issue_id": iss["id"], "actor": actor,
                                  "action": action, "reason": reason, "date": date, "obs_id": obs_id,
                                  "material_fp": fp, "fix_fp": ffp})
        if action == "ОТКЛОНЕНО" and iss["status"] != "снято":
            store.update("issue", iss["id"], {"status": "снято"})
            _hist(store, iss["id"], None, "status", iss["status"], "снято", f"решение инженера: {reason}")
        k = reevaluate(store, iss["id"], reason=f"решение: {action}")
    return iss["id"], k


def queue(store):
    return store.q("SELECT * FROM match_queue WHERE state='ожидает' ORDER BY id")


def resolve_queue(store, qid, action, actor, reason, target=None):
    """action: relink (присоединить к существующему target) | new (признать новым замечанием)."""
    require(store, actor, ("engineer",), "сопоставление замечаний")
    with store.tx("queue.resolve", actor):
        q = store.get("match_queue", qid)
        if not q or q["state"] != "ожидает":
            raise PtoError(f"элемент очереди {qid} не найден или уже решён")
        prov = store.get("issue", q["provisional_issue"])
        if action == "relink":
            if not target:
                raise PtoError("relink: не указано замечание-цель")
            t = resolve_id(store, target)
            if t["id"] == prov["id"]:
                raise PtoError("нельзя присоединить к самому себе")
            for o in store.q("SELECT id FROM observation WHERE issue_id=?", (prov["id"],)):
                store.update("observation", o["id"], {"issue_id": t["id"]})
            upd = {k: prov[k] for k in ("anchor_key", "relaxed_key", "anchor_json", "klass", "reasons_json", "title",
                                        "question", "fix_text", "fix_values_json", "fact_ids_json",
                                        "evidence_ids_json", "last_obs", "updated_run")}
            if t["status"] in ("устранено", "не_воспроизводится"):
                upd["status"] = "открыто"
            for k in ("anchor_key", "status", "klass"):
                if k in upd:
                    _hist(store, t["id"], None, k, t[k], upd[k], f"сопоставление {qid}: {reason}")
            store.update("issue", t["id"], upd)
            store.update("issue", prov["id"], {"status": "объединено", "merged_into": t["id"]})
            store.insert("issue_alias", {"id": prov["id"], "issue_id": t["id"], "reason": f"очередь {qid}: {reason}"})
            res = t["id"]
        elif action == "new":
            nid = store.next_id("issue", f"{store.meta('prefix')}-")
            row = {k: prov[k] for k in prov if k not in ("id",)}
            row.update({"id": nid, "status": "открыто", "provisional": 0, "merged_into": None})
            store.insert("issue", row)
            for o in store.q("SELECT id FROM observation WHERE issue_id=?", (prov["id"],)):
                store.update("observation", o["id"], {"issue_id": nid})
            store.update("issue", prov["id"], {"status": "объединено", "merged_into": nid})
            store.insert("issue_alias", {"id": prov["id"], "issue_id": nid, "reason": f"очередь {qid}: {reason}"})
            _hist(store, nid, None, "status", None, "открыто", f"признано новым по очереди {qid}: {reason}")
            res = nid
        else:
            raise PtoError("действие очереди: relink или new")
        store.update("match_queue", qid, {"state": "решено", "resolution": _j({"action": action, "issue": res,
                                                                               "actor": actor, "reason": reason})})
    return res


def merge(store, keep, absorb, actor, reason):
    require(store, actor, ("engineer",), "объединение замечаний")
    with store.tx("issue.merge", actor):
        a, b = resolve_id(store, keep), resolve_id(store, absorb)
        if a["id"] == b["id"]:
            raise PtoError("замечания уже объединены")
        for o in store.q("SELECT id FROM observation WHERE issue_id=?", (b["id"],)):
            store.update("observation", o["id"], {"issue_id": a["id"]})
        store.update("issue", b["id"], {"status": "объединено", "merged_into": a["id"]})
        store.insert("issue_alias", {"id": b["id"], "issue_id": a["id"], "reason": f"объединение: {reason}"})
        _hist(store, b["id"], None, "status", b["status"], "объединено", f"объединено в {a['id']}: {reason}")
        _hist(store, a["id"], None, "merge", "", b["id"], reason)
    return a["id"]


def split(store, issue_id, obs_ids, actor, reason):
    """Выделить наблюдения с иным якорем в новое замечание."""
    require(store, actor, ("engineer",), "разделение замечания")
    with store.tx("issue.split", actor):
        a = resolve_id(store, issue_id)
        obs = [store.get("observation", o) for o in obs_ids]
        if not obs or any(o is None or o["issue_id"] != a["id"] for o in obs):
            raise PtoError("наблюдения не принадлежат замечанию")
        anchors = {anchor_keys(json.loads(o["snapshot_json"])["anchor"])[0] for o in obs}
        if len(anchors) != 1:
            raise PtoError("выделяемые наблюдения должны иметь один якорь")
        akey = anchors.pop()
        if akey == a["anchor_key"]:
            raise PtoError("якорь выделяемых наблюдений совпадает с якорем замечания: разделение создало бы дубль")
        last = sorted(obs, key=lambda o: o["id"])[-1]
        snap = json.loads(last["snapshot_json"])
        _, rkey, anchor = anchor_keys(snap["anchor"])
        nid = store.next_id("issue", f"{store.meta('prefix')}-")
        p = snap["proposal"]
        klass, reasons = evaluate(store, p, None)
        store.insert("issue", {"id": nid, "anchor_key": akey, "relaxed_key": rkey, "anchor_json": _j(anchor),
                               "rule": p["rule"], "kind": p["kind"], "status": "открыто", "provisional": 0,
                               "merged_into": None, "created_run": last["run_id"], "updated_run": last["run_id"],
                               "last_obs": last["id"], **_fields_from(p, klass, reasons)})
        for o in obs:
            store.update("observation", o["id"], {"issue_id": nid})
        # ранее объединённые замечания с этим якорем теперь ведут к выделенному, иначе якорь стал бы неоднозначным
        for b in store.q("SELECT id FROM issue WHERE anchor_key=? AND id!=? AND id!=?", (akey, a["id"], nid)):
            if resolve_id(store, b["id"])["id"] == a["id"]:
                store.update("issue", b["id"], {"merged_into": nid})
                if store.get("issue_alias", b["id"]):
                    store.update("issue_alias", b["id"], {"issue_id": nid, "reason": f"после разделения {a['id']}: {reason}"})
                _hist(store, b["id"], None, "merged_into", a["id"], nid, f"разделение: {reason}")
        rest = store.q("SELECT id FROM observation WHERE issue_id=? ORDER BY id DESC LIMIT 1", (a["id"],))
        store.update("issue", a["id"], {"last_obs": rest[0]["id"] if rest else None})
        _hist(store, nid, None, "status", None, "открыто", f"выделено из {a['id']}: {reason}")
        _hist(store, a["id"], None, "split", "", nid, reason)
    return nid


def _check_proposal_binding(it, frows):
    """Якорь предложения должен соответствовать фактам (дефект N02): документы якоря = документы фактов,
    объект и характеристика — те же, поле якоря — поле одного из фактов. Дополнительные документы, не
    подтверждающие замечание фактами, указываются в context_docs и в якорь не входят."""
    from .facts import fields_compatible
    if not frows:
        if it["kind"] not in ("absence", "question"):
            raise PtoError(f"предложение «{it['title']}»: нет фактов, подтверждающих замечание")
        return
    docs, fdocs = set(it.get("docs", [])), {f["lineage_key"] for f in frows}
    if docs != fdocs:
        raise PtoError(f"предложение «{it['title']}»: документы якоря {sorted(docs)} не совпадают с документами "
                       f"фактов {sorted(fdocs)}; контекстные документы указывайте в context_docs")
    for key, col in (("subject", "subject_key"), ("attribute", "attribute")):
        vals = {f[col] for f in frows}
        if len(vals) > 1:
            raise PtoError(f"предложение «{it['title']}»: факты относятся к разным значениям {key}: {sorted(vals)} — "
                           f"замечание должно касаться одного объекта и одной характеристики")
        if it.get(key):
            if vals != {it[key]}:
                raise PtoError(f"предложение «{it['title']}»: {key} «{it[key]}» не совпадает с фактами {sorted(vals)}")
        elif len(vals) == 1:
            it[key] = vals.pop()
    if it.get("field") and not any(fields_compatible(it["field"], f["field_path"]) for f in frows):
        raise PtoError(f"предложение «{it['title']}»: поле якоря «{it['field']}» не совпадает ни с одним полем фактов "
                       f"{sorted({f['field_path'] for f in frows})}")


def submit_agent_proposals(store, items, actor):
    """Предложения подагентов или инженера (JSON с ключами вместо внутренних ID). Область пуста:
    непредложенные повторно замечания агентов не помечаются устранёнными."""
    from .intake import new_run, current_dv
    require(store, actor, ("agent", "engineer"), "предложение замечаний")
    props = []
    for it in items:
        for k in ("rule", "kind", "title"):
            if not it.get(k):
                raise PtoError(f"предложение без поля {k}")
        if not it["rule"].startswith(("AGENT_", "MANUAL_")):
            raise PtoError(f"правило предложения «{it['rule']}» должно начинаться с AGENT_ или MANUAL_")
        claimed = it.get("conclusion", "C1")
        if claimed not in ("C1", "C2", "C3"):
            raise PtoError("заключение предложения: C1, C2 или C3 (C-det — только у правил ядра)")
        notes = [] if claimed == "C1" else [f"заявленный уровень вывода {claimed} не принят: C2/C3 выводятся только "
                                            f"из записей Review/Decision"]
        fact_ids, dvs, frows = [], [], []
        for k in it.get("facts", []):
            f = store.one("SELECT f.id, f.docversion_id, f.field_path, f.attribute, s.key AS subject_key, "
                          "d.lineage_key, d.current_dv FROM fact f JOIN subject s ON s.id=f.subject_id "
                          "JOIN docversion dv ON dv.id=f.docversion_id JOIN document d ON d.id=dv.document_id "
                          "WHERE f.key=?", (k,))
            if not f:
                raise PtoError(f"предложение «{it['title']}»: факт «{k}» не найден")
            if f["current_dv"] != f["docversion_id"]:
                raise PtoError(f"предложение «{it['title']}»: факт «{k}» относится к устаревшей версии документа "
                               f"{f['lineage_key']}")
            fact_ids.append(f["id"])
            dvs.append(f["docversion_id"])
            frows.append(f)
        _check_proposal_binding(it, frows)
        fix_ids = []
        for k in it.get("fix_values", []):
            f = store.one("SELECT f.id, f.attribute, s.key AS subject_key FROM fact f JOIN subject s ON s.id=f.subject_id "
                          "WHERE f.key=?", (k,))
            if not f:
                raise PtoError(f"значение исправления «{k}» не найдено среди фактов")
            if (it.get("subject") and f["subject_key"] != it["subject"]) or \
                    (it.get("attribute") and f["attribute"] != it["attribute"]):
                raise PtoError(f"предложение «{it['title']}»: значение исправления «{k}» относится к другому объекту или "
                               f"характеристике ({f['subject_key']} / {f['attribute']})")
            fix_ids.append(f["id"])
        basis_id = None
        if it.get("basis"):
            b = store.one("SELECT id FROM basis WHERE key=?", (it["basis"],))
            if not b:
                raise PtoError(f"основание «{it['basis']}» не найдено")
            basis_id = b["id"]
        p = {"rule": it["rule"], "kind": it["kind"],
             "anchor": {"rule": it["rule"], "lineages": it.get("docs", []), "field": it.get("field", ""),
                        "subject": it.get("subject", ""), "attribute": it.get("attribute", ""), "ctx": it.get("ctx", "")},
             "facts": fact_ids, "evidence": [], "text_blocks": [], "basis_id": basis_id,
             "conclusion": "C1", "claimed_conclusion": claimed, "priority": it.get("priority", "техническое"),
             "audience": it.get("audience", "подрядчик"), "title": it["title"], "question": it.get("question", ""),
             "fix_text": it.get("fix_text", ""), "fix_values": fix_ids, "series_key": it.get("series_key", ""),
             "notes": notes, "docversions": sorted(set(dvs)), "context_docs": list(it.get("context_docs", []))}
        if it["kind"] == "absence":
            if len(it.get("docs", [])) != 1 or not it.get("field"):
                raise PtoError(f"предложение «{it['title']}»: для «отсутствует» нужны ровно один документ и поле")
            doc = it["docs"][0]
            p["absence"] = {"docversion": current_dv(store, doc), "field": it.get("field", "")}
            p["docversions"] = [p["absence"]["docversion"]]
        props.append(p)
    with store.tx("agent.proposals", actor):
        rid = new_run(store, "proposals", actor, {"предложений": len(props)}, {})
    return rid, process(store, rid, props, {}, actor)


def recompute_levels(store, actor):
    """Пересчитать F текстовых блоков и фактов по правилам происхождения P0.2.1 (например, после миграции схемы
    3 → 4) и переоценить открытые замечания с изменёнными фактами или текстовыми блоками. Каждое изменение — запись fact_level / истории;
    решения критика и инженера не удаляются, их применимость определяется отпечатком материала (N01)."""
    from .facts import compute_F
    from .provenance import text_block_level
    require(store, actor, ("engineer",), "пересчёт уровней F")
    res = {"блоков_изменено": 0, "фактов_изменено": 0, "понижено": [], "повышено": [], "замечаний_переоценено": 0}
    with store.tx("levels.recompute", actor):
        changed_tb = set()
        for tb in store.q("SELECT * FROM text_block ORDER BY id"):
            F = text_block_level(store, tb)
            if F != tb["F"]:
                store.update("text_block", tb["id"], {"F": F})
                res["блоков_изменено"] += 1
                changed_tb.add(tb["id"])
        changed = set()
        for f in store.q("SELECT * FROM fact WHERE status='действует' ORDER BY id"):
            ids = json.loads(f["evidence_json"])
            F, notes = compute_F(store, f["value_raw"], f["value_type"], ids, json.loads(f["flags_json"]),
                                 f["docversion_id"], f["field_path"])
            if F != f["F"]:
                store.update("fact", f["id"], {"F": F})
                store.insert("fact_level", {"id": store.next_id("fact_level", "FL-"), "fact_id": f["id"],
                                            "old_F": f["F"], "new_F": F,
                                            "reason": "пересчёт по происхождению (P0.2.1): " + "; ".join(notes),
                                            "evidence_json": _j(ids), "actor": actor})
                res["фактов_изменено"] += 1
                (res["понижено"] if F < f["F"] else res["повышено"]).append(f"{f['key']}: F{f['F']}→F{F}")
                changed.add(f["id"])
        for iss in store.q("SELECT * FROM issue WHERE status NOT IN ('объединено','снято') AND last_obs IS NOT NULL"):
            obs = store.get("observation", iss["last_obs"])
            tbs = set(json.loads(obs["snapshot_json"])["proposal"].get("text_blocks", [])) if obs else set()
            if changed & set(json.loads(iss["fact_ids_json"] or "[]")) or changed_tb & tbs:
                reevaluate(store, iss["id"], None, "пересчёт уровней F по происхождению")
                res["замечаний_переоценено"] += 1
    return res
