"""Ворота статусов и допуск в 02_Замечания_подрядчику. Решает код, а не модель.

Классы: РАСХОЖДЕНИЕ | НАРУШЕНИЕ | РЕДАКЦИОННОЕ | ВОПРОС | НЕПРОВЕРЕНО | ОТКЛОНЕНО.
  РАСХОЖДЕНИЕ — факты различаются: все факты ≥ F2, связь с объектом L2, вывод детерминированный (C-det) или ≥ C2.
               Неполнота согласований НЕ отменяет расхождения (уточнение 2 к ТЗ P0.1).
  НАРУШЕНИЕ   — условия расхождения/факта + основание B3 + вывод ≥ C2 + реестр согласований по объекту полный
               и нет согласования, покрывающего значение. Если не выполнено — понижается до РАСХОЖДЕНИЯ
               (когда сравниваются ≥ 2 факта) или до ВОПРОСА, с записью причины.
  РЕДАКЦИОННОЕ — правило текста (C-det) по чтению ≥ F2.
  ОТКЛОНЕНО    — замечание «отсутствует» без полного покрытия зоны; в реестр не попадает (записывается в rejected)."""
import json
from .basis import basis_level, approvals_complete, approval_items
from .coverage import absence_allowed
from .facts import fact_quote_ok

C_RANK = {"C1": 1, "C2": 2, "C-det": 2, "C3": 3}
CLASSES = ("РАСХОЖДЕНИЕ", "НАРУШЕНИЕ", "РЕДАКЦИОННОЕ", "ВОПРОС", "НЕПРОВЕРЕНО", "ОТКЛОНЕНО")
SECTION1 = ("РАСХОЖДЕНИЕ", "НАРУШЕНИЕ", "РЕДАКЦИОННОЕ")


AGENT_RULE_PREFIXES = ("AGENT_", "MANUAL_")


def material_fp(store, p):
    """Отпечаток материала наблюдения: правило, вид, якорь, факты (дословные значения, F, L, версия документа,
    доказательства), текстовые блоки, основание и его уровень. Решения критика и инженера действуют только для
    наблюдения с тем же отпечатком (дефект N01): изменились факты или доказательства — нужен новый Review/Decision."""
    from .util import canon, sha256_text
    facts = []
    for fid in p.get("facts", []):
        f = store.get("fact", fid)
        if not f:
            facts.append([fid, None])
            continue
        evs = sorted([(e["key"], e["quote_verified"]) for e in
                      (store.get("evidence", i) for i in json.loads(f["evidence_json"])) if e])
        facts.append([f["key"], f["docversion_id"], f["value_raw"], f["unit_raw"], f["F"], f["link_level"], evs])
    blocks = []
    for tid in p.get("text_blocks", []):
        tb = store.get("text_block", tid)
        blocks.append([tb["key"], tb["docversion_id"], sha256_text(tb["text_raw"]), tb["F"]] if tb else [tid, None])
    b = store.get("basis", p["basis_id"]) if p.get("basis_id") else None
    extra = {"mx": p["mx"]} if p.get("mx") else {}   # P0.2.3: только для строк матрицы — прежние отпечатки не меняются
    return sha256_text(canon({"rule": p.get("rule"), "kind": p.get("kind"), "anchor": p.get("anchor"), **extra,
                              "facts": sorted(facts, key=str), "blocks": sorted(blocks, key=str),
                              "basis": [b["key"], basis_level(store, b["id"])] if b else None,
                              "absence": p.get("absence")}))


def fix_fp(store, p):
    """Отпечаток предлагаемого исправления (A02): текст исправления (пробелы нормализованы) и значения исправления
    (ключ факта и дословное значение). Проверка критиком/инженером подтверждает исправление только с тем же
    отпечатком; подтверждение фактов (material_fp) учитывается отдельно."""
    import re
    from .util import canon, sha256_text
    vals = []
    for fid in p.get("fix_values", []):
        f = store.get("fact", fid)
        vals.append([f["key"], f["value_raw"]] if f else [fid, None])
    return sha256_text(canon({"fix_text": re.sub(r"\s+", " ", p.get("fix_text", "") or "").strip(), "fix_values": vals}))


def applicable(row, fp):
    return bool(row) and row["material_fp"] == fp


def fix_applicable(row, ffp):
    return bool(row) and row["fix_fp"] == ffp


def effective_conclusion(store, p, issue_id=None):
    """Уровень вывода выводится ядром, а не принимается из предложения (дефект D05):
    правило ядра — C-det; предложение агента или инженера — всегда C1; C2 — только по записи Review
    «НЕ_ОПРОВЕРГНУТО», C3 — только по записи Decision «ПОДТВЕРЖДЕНО», и только если запись относится к тому же
    материалу наблюдения (дефект N01)."""
    c = p.get("conclusion")
    if p.get("rule", "").startswith(AGENT_RULE_PREFIXES) or c != "C-det":
        c = "C1"
    if issue_id:
        fp = material_fp(store, p)
        rv = latest_review(store, issue_id)
        if applicable(rv, fp) and rv["verdict"] == "НЕ_ОПРОВЕРГНУТО" and C_RANK.get(c, 1) < 2:
            c = "C2"
        dc = latest_decision(store, issue_id)
        if applicable(dc, fp) and dc["action"] == "ПОДТВЕРЖДЕНО":
            c = "C3"
    return c


def current_proposal(store, issue):
    obs = store.get("observation", issue["last_obs"]) if issue["last_obs"] else None
    return json.loads(obs["snapshot_json"])["proposal"] if obs else None


def latest_review(store, issue_id):
    return store.one("SELECT * FROM review WHERE issue_id=? ORDER BY id DESC LIMIT 1", (issue_id,))


def latest_decision(store, issue_id):
    return store.one("SELECT * FROM decision WHERE issue_id=? ORDER BY id DESC LIMIT 1", (issue_id,))


def _facts(store, ids):
    return [store.get("fact", i) for i in ids if store.get("fact", i)]


def proven_difference(facts):
    """Независимая проверка ядром, что факты действительно различаются (дефект D01): kind предложения
    не принимается на веру. -> (РАЗЛИЧНО | РАВНО | НЕСОПОСТАВИМО | НЕИЗВЕСТНО, пояснение)."""
    from itertools import combinations
    from .crosscheck import comparable
    from .normalize import compare
    seen, details = set(), []
    for a, b in combinations(facts, 2):
        ok, why = comparable(a, b)
        if not ok:
            seen.add("НЕСОПОСТАВИМО")
            details.append(f"{a['key']} / {b['key']}: {why}")
            continue
        res, det = compare(a["value_type"], a, b)
        seen.add(res)
        if det:
            details.append(f"{a['key']} / {b['key']}: {det}")
    for st in ("РАЗЛИЧНО", "РАВНО", "НЕИЗВЕСТНО", "НЕСОПОСТАВИМО"):
        if st in seen:
            return st, "; ".join(details)
    return "НЕСОПОСТАВИМО", "нет пар фактов для сравнения"


def evaluate(store, p, issue_id=None):
    """-> (класс, [причины])."""
    kind = p["kind"]
    reasons = []
    if kind == "missing_doc":
        from .matrix import gate
        return gate(store, p)
    if kind == "xdoc":  # P1-MVP.2: междокументные проверки — условие перепроверяется ядром (xdoc.recheck)
        from .xdoc import gate as xgate
        return xgate(store, p)
    if kind == "absence":
        ok, why = absence_allowed(store, p["absence"]["docversion"], p["absence"]["field"])
        if not ok:
            return "ОТКЛОНЕНО", ["отсутствие не доказано: " + why]
        reasons.append("отсутствие подтверждено полным покрытием зоны")
    if kind == "question":
        return "ВОПРОС", ["вопрос по построению"] + list(p.get("notes", []))
    facts = _facts(store, p.get("facts", []))
    blocks = [store.get("text_block", i) for i in p.get("text_blocks", [])]
    levels = [f["F"] for f in facts] + [b["F"] for b in blocks if b]
    if kind != "absence" and not levels:
        return "НЕПРОВЕРЕНО", ["нет фактов или текста"]
    Fmin = min(levels) if levels else 3
    L = min([f["link_level"] for f in facts]) if facts else 2
    C = effective_conclusion(store, p, issue_id)
    if Fmin == 0:
        return "НЕПРОВЕРЕНО", ["значение не подтверждено ни одним согласующимся доказательством (F0)"]
    if kind == "editorial":
        if Fmin >= 2 and C == "C-det":
            return "РЕДАКЦИОННОЕ", reasons
        return "ВОПРОС", [f"чтение F{Fmin}: для редакционного замечания нужно ≥ F2 (второй независимый метод)"]
    base_ok, base_why = True, []
    if Fmin < 2:
        base_ok = False
        base_why.append(f"факт прочитан на уровне F{Fmin} (нужно ≥ F2)")
    if L < 2:
        base_ok = False
        base_why.append("связь значения с объектом не подтверждена (L1)")
    if C_RANK.get(C, 1) < 2:
        base_ok = False
        base_why.append(f"вывод {C}: не прошёл проверку опровержением (нужно ≥ C2)")
    diff = proven_difference(facts) if len(facts) >= 2 else ("НЕСОПОСТАВИМО", "один факт")
    if kind == "discrepancy":
        if len(facts) < 2:
            return "ВОПРОС", ["для расхождения нужны два факта"]
        if diff[0] == "РАВНО":
            return "ОТКЛОНЕНО", ["значения равны после нормализации — расхождения нет" + (f" ({diff[1]})" if diff[1] else "")]
        if diff[0] != "РАЗЛИЧНО":
            return "ВОПРОС", [f"различие ядром не доказано: {diff[0]} ({diff[1]})"] + base_why
        if base_ok:
            return "РАСХОЖДЕНИЕ", reasons + list(p.get("notes", []))
        return "ВОПРОС", base_why + list(p.get("notes", []))
    if kind in ("violation", "absence"):
        v_why = []
        B = basis_level(store, p.get("basis_id"))
        if B < 3:
            v_why.append(f"основание B{B}: применимость не подтверждена (нужно B3)")
        for sid in {f["subject_id"] for f in facts}:
            if not approvals_complete(store, sid):
                v_why.append("реестр согласований по объекту не подтверждён как полный")
            for f in facts:
                for it in approval_items(store, sid, f["attribute"]):
                    if it["decision"] in ("согласовано", "согласовано_с_условием") and it["value_norm"] == f["value_norm"]:
                        v_why.append(f"значение покрыто согласованием {it['approval_key']} п. {it['item_no']}")
        if base_ok and not v_why:
            return "НАРУШЕНИЕ", reasons
        if len(facts) >= 2 and base_ok and diff[0] == "РАЗЛИЧНО":
            return "РАСХОЖДЕНИЕ", ["вывод о нарушении не делается: " + "; ".join(v_why)]
        return "ВОПРОС", base_why + v_why + list(p.get("notes", []))
    return "ВОПРОС", [f"неизвестный вид предложения «{kind}»"]


def admit(store, issue):
    """-> (раздел 02: 1 | 2 | None, [причины недопуска])."""
    why = []
    if issue["provisional"]:
        return None, ["временный ID: требуется ручное сопоставление"]
    if issue["status"] != "открыто":
        return None, [f"статус «{issue['status']}»"]
    if issue["audience"] != "подрядчик":
        return None, ["внутреннее замечание (только заключение 01)"]
    rv = latest_review(store, issue["id"])
    dc = latest_decision(store, issue["id"])
    p = current_proposal(store, issue)
    fp = material_fp(store, p) if p else None
    ffp = fix_fp(store, p) if p else None
    rv_ok, dc_ok = applicable(rv, fp), applicable(dc, fp)
    rv_fix_ok, dc_fix_ok = fix_applicable(rv, ffp), fix_applicable(dc, ffp)
    if issue["klass"] in SECTION1:
        if rv and rv["verdict"] in ("ОПРОВЕРГНУТО", "СПОРНО"):
            # отрицательный вердикт блокирует и после изменения материала — до нового Review
            why.append(f"критик: {rv['verdict']} ({rv['reason']})" +
                       ("" if rv_ok else "; вердикт относится к прежней редакции наблюдения — нужен новый Review"))
        if rv and not rv_ok and rv["verdict"] == "НЕ_ОПРОВЕРГНУТО":
            why.append("проверка критиком относится к прежней редакции наблюдения (изменились факты или доказательства)")
        if issue["priority"] in ("критическое", "существенное") and not (rv_ok and rv["verdict"] == "НЕ_ОПРОВЕРГНУТО"):
            why.append(f"приоритет «{issue['priority']}»: нужна проверка критиком «НЕ_ОПРОВЕРГНУТО» текущего наблюдения")
        if issue["priority"] == "критическое" and not (dc_ok and dc["action"] == "ПОДТВЕРЖДЕНО"):
            why.append("критическое: нужно подтверждение инженера для текущего наблюдения")
        # исправление (A02): где допуск опирается на Review (предложение агента, приоритет «существенное»/«критическое»),
        # проверенным должно быть именно текущее исправление; иначе — только подтверждение фактов
        needs_review = issue["rule"].startswith(AGENT_RULE_PREFIXES) or issue["priority"] in ("критическое", "существенное")
        if needs_review and rv_ok and rv["verdict"] == "НЕ_ОПРОВЕРГНУТО" and not rv_fix_ok:
            why.append("исправление изменено после проверки критиком — нужна повторная проверка исправления "
                       "(подтверждение фактов сохранено)")
        if issue["priority"] == "критическое" and dc_ok and dc["action"] == "ПОДТВЕРЖДЕНО" and not dc_fix_ok:
            why.append("исправление изменено после решения инженера — нужно повторное подтверждение исправления")
        for fid in json.loads(issue["fix_values_json"] or "[]"):
            f = store.get("fact", fid)
            if not f or f["F"] < 2:
                why.append(f"значение в исправлении не прослеживается к факту ≥ F2 ({fid})")
        for fid in json.loads(issue["fact_ids_json"] or "[]"):
            f = store.get("fact", fid)
            if f and not fact_quote_ok(store, f):
                why.append(f"факт {f['key']}: цитата не подтверждена в месте (нет дословного совпадения "
                           f"и нет двух согласованных независимых чтений одного места)")
        if why:
            return None, why
        return 1, []
    if issue["klass"] == "ВОПРОС":
        if not (issue["question"] or "").strip():
            return None, ["вопрос без формулировки"]
        if rv and rv["verdict"] == "ОПРОВЕРГНУТО":
            return None, [f"критик: ОПРОВЕРГНУТО ({rv['reason']})"]
        return 2, []
    return None, [f"класс {issue['klass']}"]
