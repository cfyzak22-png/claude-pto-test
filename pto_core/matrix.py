"""Матрица комплектности исполнительной документации (P0.2.3).

Требуемость документа вычисляется ядром по ПРАВИЛАМ профиля (profiles/requirements/*.json), а не по названию работы.
Пункт состава ИД (приказ 344/пр, приложение № 1) называет ВИД документа; он сам по себе не устанавливает, что для
конкретной работы нужен отдельный документ. Поэтому у каждого правила есть условия по характеристикам работы и
объекта (скрываемость, возможность последующего контроля, режим работ, объект капитального строительства, законченный
участок сети, отступления от проекта, предусмотренные испытания…) или признак «только по явному источнику» (перечень
ИД, утверждённый заказчиком, проект, договор, согласование).

Требуемость (REQ):
  требуется          — (а) пункт утверждённого заказчиком перечня ИД / проекта / договора, документ источника есть в
                       описи и загружен инженером; или (б) все условия правила установлены, пункт состава ИД на даты
                       работ не ниже B3 для области профиля и профиль (сопоставление работ) утверждён инженером;
                       или (в) решение инженера по строке с основанием;
  не_требуется       — установлено, что условие не выполнено или действует исключение, и явный источник документ не
                       требует (или решение инженера с обоснованием);
  требуется_выяснить — всё остальное: условие не установлено, работа или её вид не подтверждены, профиль не утверждён,
                       основание ниже B3, источники противоречат друг другу.
Наличие (PRES) — отдельная ось: «не предоставлен для проверки» НЕ означает, что документ не оформлен; «подтверждено
отсутствие» — только запись инженера со ссылкой на источник подтверждения (письмо, реестр ИД подрядчика…).
Замечание «документ отсутствует» (MX_ABSENT) — НАРУШЕНИЕ только при «требуется» (B3, высокая уверенность: условия
установлены документами или инженером, а не типовыми значениями профиля) и «подтверждено отсутствие»;
при «не предоставлен для проверки» — ВОПРОС (запрос документа); в остальных случаях замечания нет.

Значения характеристик: название работы или договора НИКОГДА не устанавливает значение; типовое значение профиля —
только после утверждения профиля инженером; документное значение — если записал инженер или факт прочитан ≥ F2;
противоречащие значения — «не установлено» и спорный случай."""
import json, re
from .util import PtoError, canon, sha256_text, parse_date, today
from .roles import require, role_of

FORMAT = "pto-req-profile/1"
REQ = ("требуется", "не_требуется", "требуется_выяснить")
PRES = ("предоставлен", "предоставлен_связь_не_подтверждена", "не_предоставлен_для_проверки",
        "подтверждено_отсутствие", "не_установлено")
DOC_SOURCES = ("РД", "ПД", "проект", "перечень_ИД", "договор", "ОЖР", "смета", "акт", "согласование", "письмо")
SOURCE_KINDS = DOC_SOURCES + ("инженер", "название")
TARGET_KINDS = ("работа", "материал")
REQ_SOURCE_KINDS = ("перечень_ИД", "проект", "договор", "согласование")
TYPE_BASES = ("код", "инженер", "название")
OPS = ("eq", "ne", "in", "not_in")
BASIS_TYPES = ("сам_документ", "норма_отсылка", "договор", "проект", "перечень_ИД")
NORM_BASES = ("сам_документ", "норма_отсылка")
# формулировка исключения в цитате (R04): без неё ссылка на положение не считается исключением
EXC_WORDING = re.compile(r"\bне\s+(требу|составля|оформля|подлеж|распростран|применя|предусматрива|выполня|освидетельствов)"
                         r"|за\s+исключением|кроме\s+случаев|допускается\s+не|освобожда")
DOC_BASES = ("договор", "проект", "перечень_ИД")
OBJECT = "ОБЪЕКТ"
RULE = "MX_ABSENT"
# вид документа в описи не установлен или запись описи — контейнер (сводный PDF, комплект), а не логический документ
UNKNOWN_DOC_TYPES = ("", "неизвестно", "не_установлен", "сводный", "сводный_PDF", "комплект", "пакет")


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


# ---------------------------------------------------------------- профиль
def _check_rule(r, types):
    k = r.get("key") or "?"
    for f in ("key", "doc_kind", "title", "applies"):
        if not r.get(f):
            raise PtoError(f"правило {k}: нет поля {f}")
    if r["applies"] not in ("работа", "материал", "объект"):
        raise PtoError(f"правило {k}: applies «{r['applies']}» (работа | материал | объект)")
    conds = r.get("conditions", [])
    if not conds and not r.get("explicit_only"):
        # запрет правила «название работы → обязательный документ»: требуемость должна зависеть от условий
        raise PtoError(f"правило {k}: нет условий требуемости — документ не может требоваться только по виду "
                       f"(названию) работы; задайте условия или explicit_only")
    for c in conds + r.get("exceptions", []):
        if not c.get("attr") or c.get("op") not in OPS or "value" not in c:
            raise PtoError(f"правило {k}: условие {c} (нужны attr, op из {OPS}, value)")
        if c["attr"] in ("название", "наименование", "вид_работ_по_названию"):
            raise PtoError(f"правило {k}: условие по названию работы недопустимо")
    if r["applies"] != "объект":
        bad = [t for t in r.get("work_types", []) if t not in types]
        if not r.get("work_types") or bad:
            raise PtoError(f"правило {k}: work_types не заданы или не описаны в профиле: {bad}")
    dts = r.get("doc_types")
    if dts is not None and (not isinstance(dts, list) or not dts or not all(isinstance(x, str) and x for x in dts)
                            or any(x in UNKNOWN_DOC_TYPES for x in dts)):
        raise PtoError(f"правило {k}: doc_types — непустой список видов документов описи")
    comp = r.get("composition")
    if comp and not all(comp.get(x) for x in ("doc", "no")):
        raise PtoError(f"правило {k}: composition — нужны doc и no")


def load_profile(store, prof, actor, file_sha=None):
    require(store, actor, ("engineer",), "загрузка профиля требуемости ИД")
    if prof.get("format") != FORMAT:
        raise PtoError(f"профиль: формат «{prof.get('format')}» (нужен {FORMAT})")
    for f in ("key", "title", "scope", "version"):
        if not prof.get(f):
            raise PtoError(f"профиль: нет поля {f}")
    types = {t["key"]: t for t in prof.get("work_types", [])}
    for t in prof.get("work_types", []):
        if t.get("kind", "работа") not in TARGET_KINDS:
            raise PtoError(f"вид {t['key']}: kind «{t.get('kind')}»")
        for a in t.get("defaults", {}):
            if a in ("название", "наименование"):
                raise PtoError(f"вид {t['key']}: типовое значение по названию недопустимо")
    keys = [r.get("key") for r in prof.get("rules", [])]
    if len(set(keys)) != len(keys):
        raise PtoError("профиль: повторяющиеся ключи правил")
    for r in prof.get("rules", []):
        _check_rule(r, types)
    sha = sha256_text(canon(prof))
    ex = store.one("SELECT id FROM mx_profile WHERE key=?", (prof["key"],))
    row = {"key": prof["key"], "version": prof["version"], "title": prof["title"], "sha": sha,
           "file_sha": file_sha or "", "json": _j(prof)}
    if ex:
        store.update("mx_profile", ex["id"], row)
        return ex["id"]
    pid = store.next_id("mx_profile", "MXP-")
    store.insert("mx_profile", {"id": pid, **row})
    return pid


def _profile(store, key=None):
    rows = store.q("SELECT * FROM mx_profile ORDER BY id")
    if key:
        rows = [r for r in rows if r["key"] == key]
    if not rows:
        raise PtoError("профиль требуемости ИД не загружен" + (f": {key}" if key else ""))
    if len(rows) > 1:
        raise PtoError("загружено несколько профилей — укажите профиль")
    r = rows[0]
    return r, json.loads(r["json"])


# ---------------------------------------------------------------- данные объекта
def _doc_exists(store, lin):
    return bool(lin) and bool(store.one("SELECT id FROM document WHERE lineage_key=?", (lin,)))


def add_target(store, w, actor):
    """Работа или материал объекта: {key, name, kind, work_type?, type_basis?, source_kind, source_ref}."""
    require(store, actor, ("engineer", "agent"), "регистрация работы/материала объекта")
    for f in ("key", "name", "source_kind"):
        if not w.get(f):
            raise PtoError(f"работа: нет поля {f}")
    if w["key"] == OBJECT:
        raise PtoError(f"ключ «{OBJECT}» зарезервирован")
    kind = w.get("kind", "работа")
    if kind not in TARGET_KINDS:
        raise PtoError(f"работа {w['key']}: kind «{kind}»")
    if w["source_kind"] not in SOURCE_KINDS:
        raise PtoError(f"работа {w['key']}: источник «{w['source_kind']}» (допустимо: {', '.join(SOURCE_KINDS)})")
    tb = w.get("type_basis") or ("название" if not w.get("work_type") else "код")
    if tb not in TYPE_BASES:
        raise PtoError(f"работа {w['key']}: type_basis «{tb}»")
    if tb == "инженер":
        require(store, actor, ("engineer",), "сопоставление вида работы инженером")
    if store.one("SELECT id FROM mx_target WHERE key=?", (w["key"],)):
        raise PtoError(f"работа «{w['key']}» уже зарегистрирована")
    tid = store.next_id("mx_target", "MXT-")
    store.insert("mx_target", {"id": tid, "key": w["key"], "name": w["name"], "kind": kind,
                               "work_type": w.get("work_type") or "", "type_basis": tb if w.get("work_type") else "",
                               "source_kind": w["source_kind"], "source_ref": w.get("source_ref", ""),
                               "fact_key": w.get("fact", ""), "actor": actor, "role": role_of(store, actor) or ""})
    return tid


def set_attr(store, a, actor):
    """Характеристика работы / материала / документа / ОБЪЕКТА: {target, attr, value, source_kind, source_ref, fact?}."""
    require(store, actor, ("engineer", "agent"), "характеристика работы")
    for f in ("target", "attr", "value", "source_kind"):
        if a.get(f) in (None, ""):
            raise PtoError(f"характеристика: нет поля {f}")
    if a["source_kind"] not in SOURCE_KINDS:
        raise PtoError(f"характеристика {a['target']}.{a['attr']}: источник «{a['source_kind']}»")
    if a["source_kind"] == "инженер":
        require(store, actor, ("engineer",), "характеристика от инженера")
    aid = store.next_id("mx_attr", "MXA-", 5)
    store.insert("mx_attr", {"id": aid, "target": a["target"], "attr": a["attr"], "value": str(a["value"]),
                             "source_kind": a["source_kind"], "source_ref": a.get("source_ref", ""),
                             "fact_key": a.get("fact", ""), "actor": actor, "role": role_of(store, actor) or "",
                             "date": today(), "status": "действует"})
    return aid


def add_req_source(store, r, actor):
    """Явный источник требований: перечень ИД (утверждён заказчиком), проект, договор, согласование.
    {key, kind, lineage_key, ref, approved_by?, approved_date?, complete?, items: [{doc_kind, target?|work_type?,
    required: true|false, note}]}."""
    require(store, actor, ("engineer",), "источник требований к составу ИД")
    for f in ("key", "kind", "ref"):
        if not r.get(f):
            raise PtoError(f"источник требований: нет поля {f}")
    if r["kind"] not in REQ_SOURCE_KINDS:
        raise PtoError(f"источник {r['key']}: вид «{r['kind']}» (допустимо: {', '.join(REQ_SOURCE_KINDS)})")
    if store.one("SELECT id FROM mx_source WHERE key=?", (r["key"],)):
        raise PtoError(f"источник требований «{r['key']}» уже загружен")
    for it in r.get("items", []):
        if not it.get("doc_kind") or not isinstance(it.get("required", True), bool):
            raise PtoError(f"источник {r['key']}: пункт {it} — нужны doc_kind и required (true|false)")
    sid = store.next_id("mx_source", "MXS-")
    store.insert("mx_source", {"id": sid, "key": r["key"], "kind": r["kind"], "ref": r["ref"],
                               "lineage_key": r.get("lineage_key", ""), "approved_by": r.get("approved_by", ""),
                               "approved_date": r.get("approved_date", ""), "complete": 1 if r.get("complete") else 0,
                               "items_json": _j(r.get("items", [])), "actor": actor})
    return sid


def set_presence(store, p, actor):
    """Связь документа описи со строкой матрицы или подтверждённое отсутствие.
    {row, status: предоставлен | подтверждено_отсутствие, lineage_key?, link_basis: инженер|реестр_ИД|название, ref, reason}"""
    st = p.get("status")
    if st not in ("предоставлен", "подтверждено_отсутствие"):
        raise PtoError(f"наличие: статус «{st}» (предоставлен | подтверждено_отсутствие)")
    if not p.get("row"):
        raise PtoError("наличие: не указана строка матрицы (row)")
    rule, tk = _split_row(store, p["row"])
    if tk != OBJECT and not store.one("SELECT id FROM mx_target WHERE key=?", (tk,)):
        raise PtoError(f"наличие: работа/материал «{tk}» строки {p['row']} не зарегистрированы")
    if st == "подтверждено_отсутствие":
        require(store, actor, ("engineer",), "подтверждение отсутствия документа")
        if not (p.get("ref") or "").strip() or not (p.get("reason") or "").strip():
            raise PtoError("подтверждённое отсутствие: нужны ссылка на источник подтверждения (ref) и обоснование — "
                           "отсутствие документа в предоставленном комплекте отсутствием не является")
    else:
        require(store, actor, ("engineer", "agent"), "связь документа со строкой матрицы")
        if not _doc_exists(store, p.get("lineage_key")):
            raise PtoError(f"наличие: документа «{p.get('lineage_key')}» нет в описи")
        lb = p.get("link_basis") or "название"
        if lb not in ("инженер", "реестр_ИД", "название"):
            raise PtoError(f"наличие: основание связи «{lb}»")
        if lb != "название" and role_of(store, actor) != "engineer":
            lb = "название"   # связь, записанная не инженером, — только предположение
        fit, dt = doc_kind_fit(store, p["lineage_key"], rule)
        if fit == "несовместим":
            raise PtoError(f"наличие: документ «{p['lineage_key']}» в описи имеет вид «{dt}», а строка {p['row']} "
                           f"требует «{rule['doc_kind']}» (допустимо: {', '.join(_accepted(rule))}) — связь отклонена; "
                           f"если вид в описи определён неверно, исправьте классификацию документа")
        p = {**p, "link_basis": lb}
    pid = store.next_id("mx_presence", "MXN-", 5)
    store.insert("mx_presence", {"id": pid, "row_key": p["row"], "status": st, "lineage_key": p.get("lineage_key", ""),
                                 "link_basis": p.get("link_basis") or ("" if st != "предоставлен" else "название"),
                                 "ref": p.get("ref", ""), "reason": p.get("reason", ""), "actor": actor,
                                 "date": today(), "status_rec": "действует"})
    return pid


def load(store, data, actor):
    """Манифест объекта: {targets, attrs, sources, presence}."""
    n = {"работ": 0, "характеристик": 0, "источников": 0, "связей": 0}
    for w in data.get("targets", []):
        add_target(store, w, actor)
        n["работ"] += 1
    for a in data.get("attrs", []):
        set_attr(store, a, actor)
        n["характеристик"] += 1
    for r in data.get("sources", []):
        add_req_source(store, r, actor)
        n["источников"] += 1
    for p in data.get("presence", []):
        set_presence(store, p, actor)
        n["связей"] += 1
    return n


# ---------------------------------------------------------------- решения инженера
def _rule_sha(rule):
    return sha256_text(canon(rule))


def approve_profile(store, d, actor):
    """Утверждение проекта профиля для объекта: сопоставление работ по названию (снимок), типовые значения
    профиля, применимость пунктов состава ИД к области профиля (через нормативный реестр, основание —
    обязательность самого приказа). Спорные работы утверждением не покрываются."""
    require(store, actor, ("engineer",), "утверждение профиля требуемости ИД")
    from . import norms as N
    prow, prof = _profile(store, d.get("profile"))
    if not (d.get("reason") or "").strip():
        raise PtoError("утверждение профиля: нужно обоснование")
    mapping, disputes = {}, []
    for t in store.q("SELECT * FROM mx_target ORDER BY id"):
        wt, why = _proposed_type(t, prof)
        if wt:
            mapping[t["key"]] = wt
        else:
            disputes.append(f"{t['key']}: {why}")
    dates = sorted({x for t in [OBJECT] + list(mapping) for x in _dates(store, t)})
    confirmed = []
    for comp in {_j(r["composition"]) for r in prof["rules"] if r.get("composition")}:
        c = json.loads(comp)
        try:
            cid = N.clause_id(store, c["doc"], c.get("part", ""), c["no"])
        except PtoError as e:
            confirmed.append(f"{c['doc']} {c.get('part', '')} п. {c['no']}: {e}")
            continue
        lv = N.clause_level(store, cid, dates, prof["scope"])
        if lv["B"] >= 3:
            continue
        if lv["B"] < 2:
            confirmed.append(f"{lv['ref']}: B{lv['B']} — применимость не подтверждается")
            continue
        N.confirm_applicability(store, {"doc": c["doc"], "part": c.get("part", ""), "no": c["no"], "dates": dates,
                                        "scope": [prof["scope"]], "basis_type": "сам_документ",
                                        "condition": "вид документа состава ИД; требуемость — по условиям правил профиля",
                                        "reason": d["reason"]}, actor)
        confirmed.append(f"{lv['ref']}: применимость к «{prof['scope']}» подтверждена")
    did = store.next_id("mx_decision", "MXD-")
    store.insert("mx_decision", {"id": did, "row_key": "ПРОФИЛЬ:" + prow["key"], "decision": "утвердить_профиль",
                                 "basis_type": "", "basis_ref": _j(mapping), "reason": d["reason"], "actor": actor,
                                 "date": today(), "fp": prow["sha"], "status": "действует"})
    return {"решение": did, "сопоставлено": len(mapping), "спорные_не_утверждены": disputes, "пункты_состава": confirmed}


def decide_row(store, d, actor):
    """Решение инженера по строке: {row, decision: требуется|не_требуется, basis_type, basis_ref, basis_doc?,
    basis_clause?, reason}. Для «не требуется» основание обязательно и проверяемо: документ описи (проект, договор,
    перечень ИД) или пункт нормы из реестра («документ|часть|пункт»). Прежние решения не удаляются — действует
    последнее, история сохраняется."""
    require(store, actor, ("engineer",), "решение по строке матрицы ИД")
    if d.get("decision") not in ("требуется", "не_требуется"):
        raise PtoError("решение: decision — требуется | не_требуется")
    if not (d.get("reason") or "").strip():
        raise PtoError("решение: нужно обоснование")
    what = "обязательности" if d["decision"] == "требуется" else "исключения"
    if d.get("basis_type") not in BASIS_TYPES:
        raise PtoError(f"решение «{d['decision']}»: основание {what} basis_type из {BASIS_TYPES}")
    if not (d.get("basis_ref") or "").strip():
        raise PtoError(f"решение «{d['decision']}»: нужна ссылка на основание {what} (basis_ref) — пункт нормы, "
                       f"проекта, договора или перечня ИД")
    doc, clause = (d.get("basis_doc") or "").strip(), (d.get("basis_clause") or "").strip()
    if doc and not _doc_exists(store, doc):
        raise PtoError(f"решение: документа основания «{doc}» нет в описи")
    if clause:
        _clause_of(store, clause)
    if d["decision"] == "не_требуется":
        if d["basis_type"] in DOC_BASES and not doc:
            raise PtoError(f"решение «не требуется» по основанию «{d['basis_type']}»: укажите документ описи "
                           f"(basis_doc), в котором установлено исключение")
        if d["basis_type"] in NORM_BASES and not clause:
            raise PtoError("решение «не требуется» по норме: укажите пункт реестра (basis_clause «документ|часть|пункт»)")
    ex = {}
    if d["decision"] == "не_требуется":
        # R04: исключение проверяется по содержанию при вычислении строки (_exception_check): дословная цитата
        # положения, к чему оно относится, его условие, страница документа. Без них решение записывается, но
        # исключение считается неподтверждённым — строка «требуется выяснить»
        ex = {"quote": (d.get("basis_quote") or "").strip(), "applies_to": (d.get("basis_applies_to") or "").strip(),
              "condition": (d.get("basis_condition") or "").strip(), "page": str(d.get("basis_page") or "").strip()}
        if ex["condition"] and ex["condition"] != "безусловно" and not re.fullmatch(r"[^=\s][^=]*=[^=]+", ex["condition"]):
            raise PtoError("решение «не требуется»: условие исключения (basis_condition) — «характеристика=значение» "
                           "или «безусловно»")
        if ex["page"] and not ex["page"].isdigit():
            raise PtoError("решение «не требуется»: страница положения (basis_page) — номер страницы")
    rule, target = _split_row(store, d.get("row"))
    ref = d["basis_ref"] if not (doc or clause or ex) else _j({"ref": d["basis_ref"], "doc": doc, "clause": clause,
                                                              **ex})
    did = store.next_id("mx_decision", "MXD-")
    store.insert("mx_decision", {"id": did, "row_key": d["row"], "decision": d["decision"],
                                 "basis_type": d.get("basis_type", ""), "basis_ref": ref,
                                 "reason": d["reason"], "actor": actor, "date": today(), "fp": _rule_sha(rule),
                                 "status": "действует"})
    return did


def _clause_of(store, clause):
    from . import norms as N
    parts = clause.split("|")
    if len(parts) != 3:
        raise PtoError(f"пункт нормы «{clause}»: ожидается «документ|часть|пункт»")
    return N.clause_id(store, *parts)


def _dec_basis(dec):
    """Ссылка решения: прежние решения — текст; новые с документом или пунктом — JSON {ref, doc, clause}."""
    r = dec["basis_ref"] or ""
    if r.startswith("{"):
        try:
            x = json.loads(r)
            return {k: x.get(k, "") for k in ("ref", "doc", "clause", "quote", "applies_to", "condition", "page")}
        except ValueError:
            pass
    return {"ref": r, "doc": "", "clause": "", "quote": "", "applies_to": "", "condition": "", "page": ""}


def _norm_q(s):
    s = re.sub(r"[«»“”„\"']", "", str(s or "")).replace("ё", "е").replace("Ё", "Е")
    return re.sub(r"\s+", " ", re.sub(r"[‐-―−]", "-", s)).strip().casefold()


def _exception_check(ctx, dec, db, rule, tkey, wt, wt_ok, dates):
    """R04: существование документа или пункта и B3 не доказывают исключение. -> (подтверждено?, пояснение).
    Проверяется: (1) положение содержит заявленное исключение — цитата найдена в подтверждённом тексте редакции пункта
    на даты работ или в текстовом блоке F≥2 текущей версии документа (на указанной странице); (2) это не тот же пункт,
    на котором основано требование; (3) исключение относится к этой строке; (4) условие исключения установлено."""
    from . import norms as N
    if len(db["quote"]) < 10:
        return False, "дословная цитата положения-исключения не указана (basis_quote)"
    if not db["applies_to"]:
        return False, "не указано, к чему относится исключение (basis_applies_to)"
    if not db["condition"]:
        return False, "условие исключения не указано (basis_condition: «характеристика=значение» или «безусловно»)"
    q = _norm_q(db["quote"])
    if not EXC_WORDING.search(q):
        return False, ("цитата не содержит формулировки исключения («не требуется», «не составляется», «за исключением», "
                       "«допускается не»…) — смысл исключения не подтверждён")
    if dec["basis_type"] in NORM_BASES:
        comp = rule.get("composition") or {}
        if db["clause"] == f"{comp.get('doc')}|{comp.get('part', '')}|{comp.get('no')}":
            return False, "тот же пункт, на котором основано требование, не может быть исключением из него"
        try:
            v, st, why = N.select_version(ctx.store, _clause_of(ctx.store, db["clause"]), dates)
        except PtoError as e:
            return False, str(e)
        if not v or st != "ОДНОЗНАЧНО" or v["status"] != "подтверждена":
            return False, f"текст пункта {db['clause']} на даты работ не подтверждён ({why or st})"
        if q not in _norm_q(v["text"]):
            return False, f"цитата не найдена в тексте пункта {db['clause']} ({v['label']})"
    else:
        d = ctx.store.one("SELECT current_dv FROM document WHERE lineage_key=?", (db["doc"],))
        blocks = ctx.store.q("SELECT text_raw FROM text_block WHERE docversion_id=? AND page=? AND F>=2",
                             (d["current_dv"] if d else "", int(db["page"] or 0)))
        if not any(q in _norm_q(b["text_raw"]) for b in blocks):
            return False, (f"положение не подтверждено чтением: в текущей версии «{db['doc']}» на стр. {db['page'] or '?'} "
                           f"нет текстового блока F≥2 с этой цитатой")
    if db["applies_to"] not in {tkey, wt}:
        return False, f"исключение относится к «{db['applies_to']}», а не к «{tkey}» ({wt or 'вид не определён'})"
    if db["condition"] != "безусловно":
        attr, val = (x.strip() for x in db["condition"].split("=", 1))
        got, src, dispute, typ = ctx.value(tkey, attr, wt, wt_ok)
        if got is None or got != val or typ:
            return False, (f"условие исключения «{attr} = {val}» не подтверждено документами"
                           f" (установлено: {got if got is not None else 'не установлено'}"
                           f"{', типовое значение профиля' if typ and got is not None else ''})")
    return True, "исключение подтверждено: цитата найдена в источнике, относится к строке, условие установлено"


def _decision_level(ctx, dec, db, dates):
    """-> (B | None, пояснение): B3 — документ основания есть в описи (проект, договор, перечень ИД) или уровень
    пункта нормы на даты работ; без проверяемой ссылки — None."""
    from . import norms as N
    if dec["basis_type"] in NORM_BASES:
        if not db["clause"]:
            return None, "пункт нормы не указан"
        try:
            lv = N.clause_level(ctx.store, _clause_of(ctx.store, db["clause"]), dates, ctx.prof["scope"])
        except PtoError as e:
            return None, str(e)
        return lv["B"], f"{lv['ref']} B{lv['B']}"
    if not db["doc"]:
        return None, "документ основания не указан"
    if not _doc_exists(ctx.store, db["doc"]):
        return None, f"документа «{db['doc']}» нет в описи"
    return 3, f"документ описи {db['doc']}"


def _split_row(store, row_key):
    if not row_key or "|" not in row_key:
        raise PtoError(f"строка матрицы «{row_key}»: ожидается <правило>|<работа>")
    rk, tk = row_key.split("|", 1)
    _, prof = _profile(store)
    rule = next((r for r in prof["rules"] if r["key"] == rk), None)
    if not rule:
        raise PtoError(f"правило «{rk}» нет в профиле")
    return rule, tk


# ---------------------------------------------------------------- вычисление
def _approval(store, prow):
    d = store.one("SELECT * FROM mx_decision WHERE row_key=? AND status='действует' ORDER BY id DESC LIMIT 1",
                  ("ПРОФИЛЬ:" + prow["key"],))
    if not d:
        return None, "профиль не утверждён инженером"
    if role_of(store, d["actor"]) != "engineer":
        return None, f"профиль утвердил «{d['actor']}» без действующей роли инженера"
    if d["fp"] != prow["sha"]:
        return None, "профиль изменён после утверждения — нужно повторное утверждение"
    return json.loads(d["basis_ref"]), ""


def _match_types(name, prof, kind):
    n = (name or "").lower().replace("ё", "е")
    hits = []
    for t in prof.get("work_types", []):
        if t.get("kind", "работа") != kind:
            continue
        if any(re.search(m, n) for m in t.get("match", [])) and not any(re.search(x, n) for x in t.get("exclude", [])):
            hits.append(t["key"])
    return hits


def _proposed_type(t, prof):
    """-> (вид | None, пояснение) — для утверждения сопоставления по названию."""
    if t["work_type"]:
        return t["work_type"], t["type_basis"]
    hits = _match_types(t["name"], prof, t["kind"])
    if len(hits) == 1:
        return hits[0], "по названию"
    if not hits:
        return None, "вид работы по названию не определён"
    return None, "название подходит к нескольким видам: " + ", ".join(hits)


def doc_kind_fit(store, lin, rule):
    """-> («совместим» | «не_установлен» | «несовместим», вид в описи). Вид проверяется у логического документа описи
    (для сводного PDF — у документа-раздела, а не у файла); запись-контейнер даёт «не_установлен»."""
    d = store.one("SELECT doc_type FROM document WHERE lineage_key=?", (lin,))
    dt = ((d or {}).get("doc_type") or "").strip()
    if dt in UNKNOWN_DOC_TYPES:
        return "не_установлен", dt
    return ("совместим" if dt.casefold() in {x.casefold() for x in _accepted(rule)} else "несовместим"), dt


def _accepted(rule):
    return rule.get("doc_types") or [rule["doc_kind"]]


def _norm_val(v):
    return re.sub(r"\s+", " ", str(v or "")).strip().casefold()


def _fact_fits(store, row, f):
    """Факт F≥2 удостоверяет прочтение конкретного значения — но не любой характеристики, на которую сослались.
    -> пояснение несоответствия или None (предмет, атрибут, значение, документ и его текущая версия)."""
    d = store.one("SELECT id, current_dv FROM document WHERE lineage_key=?", (row["source_ref"],))
    dv = store.one("SELECT document_id FROM docversion WHERE id=?", (f["docversion_id"],))
    if not d or not dv or dv["document_id"] != d["id"]:
        return f"факт {f['key']} прочитан из другого документа, чем источник «{row['source_ref']}»"
    if f["docversion_id"] != d["current_dv"]:
        return f"факт {f['key']} прочитан из прежней версии «{row['source_ref']}»"
    subj = store.one("SELECT key, kind FROM subject WHERE id=?", (f["subject_id"],)) or {}
    tgt = row["target"] if "attr" in row else row["key"]
    if subj.get("key") != tgt and not (tgt == OBJECT and subj.get("kind") == "объект"):
        return f"факт {f['key']} относится к «{subj.get('key', '?')}», а не к «{tgt}»"
    if "attr" in row:
        if f["attribute"] != row["attr"]:
            return f"факт {f['key']} — о характеристике «{f['attribute']}», а не «{row['attr']}»"
        if _norm_val(row["value"]) not in (_norm_val(f["value_raw"]), _norm_val(f["value_norm"])):
            return f"факт {f['key']}: прочитано «{f['value_raw']}», заявлено «{row['value']}»"
    return None


def _source_established(store, row):
    """-> (установлено?, пояснение) для источника значения/работы."""
    sk = row["source_kind"]
    if sk == "название":
        return False, "по названию (предположение)"
    if sk == "инженер":
        return (role_of(store, row["actor"]) == "engineer"), "инженер"
    if not _doc_exists(store, row["source_ref"]):
        return False, f"{sk}: документа «{row['source_ref']}» нет в описи"
    if row.get("fact_key"):
        f = store.one("SELECT * FROM fact WHERE key=? AND status='действует'", (row["fact_key"],))
        if not f:
            return False, f"{sk} {row['source_ref']}: факт {row['fact_key']} не найден или отозван"
        bad = _fact_fits(store, row, f)
        if bad:
            return False, f"{sk} {row['source_ref']}: {bad} — не подтверждает это значение"
        if f["F"] >= 2:
            return True, f"{sk} {row['source_ref']} (факт F{f['F']})"
        return False, f"{sk} {row['source_ref']}: факт {row['fact_key']} прочитан ниже F2"
    if role_of(store, row["actor"]) == "engineer":
        return True, f"{sk} {row['source_ref']} (записал инженер)"
    return False, f"{sk} {row['source_ref']}: записано без роли инженера и без факта ≥ F2"


def _dates(store, target):
    out = []
    for r in store.q("SELECT * FROM mx_attr WHERE target=? AND attr='дата_работ' AND status='действует'", (target,)):
        for part in re.split(r"\s*(?:–|—|-{1,2}|\.\.)\s*(?=\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-)", r["value"]):
            d, err = parse_date(part)
            if d:
                out.append(d.strftime("%d.%m.%Y"))
    return out


class _Ctx:
    def __init__(self, store, prof_key=None):
        self.store = store
        self.prow, self.prof = _profile(store, prof_key)
        self.types = {t["key"]: t for t in self.prof.get("work_types", [])}
        self.mapping, self.appr_why = _approval(store, self.prow)
        self.targets = {t["key"]: t for t in store.q("SELECT * FROM mx_target ORDER BY id")}
        self.attrs = {}
        for a in store.q("SELECT * FROM mx_attr WHERE status='действует' ORDER BY id"):
            self.attrs.setdefault(a["target"], []).append(a)
        self.sources = store.q("SELECT * FROM mx_source ORDER BY id")
        self.presence = {}
        for p in store.q("SELECT * FROM mx_presence WHERE status_rec='действует' ORDER BY id"):
            self.presence.setdefault(p["row_key"], []).append(p)
        self.unclassified = [d["lineage_key"] for d in store.q(
            "SELECT lineage_key, doc_type FROM document WHERE layer='ИД' ORDER BY id")
            if (d["doc_type"] or "").strip() in UNKNOWN_DOC_TYPES]

    def work_type(self, t):
        """-> (вид | None, подтверждён?, пояснение)."""
        if t["work_type"] and t["type_basis"] in ("код", "инженер"):
            if t["type_basis"] == "инженер" and role_of(self.store, t["actor"]) != "engineer":
                return t["work_type"], False, "вид указан без роли инженера"
            return t["work_type"], True, f"вид по {t['type_basis']}у" if t["type_basis"] == "код" else "вид указал инженер"
        wt, why = _proposed_type(t, self.prof)
        if not wt:
            return None, False, why
        ok = bool(self.mapping) and self.mapping.get(t["key"]) == wt
        return wt, ok, ("сопоставление по названию утверждено с профилем" if ok else
                        f"вид «{wt}» предложен по названию — {self.appr_why or 'не входит в утверждённое сопоставление'}")

    def value(self, target, attr, wt, wt_ok):
        """-> (значение | None, источник/пояснение, спор | None, типовое?)."""
        rows = [a for a in self.attrs.get(target, []) if a["attr"] == attr]
        if not rows and target != OBJECT:
            rows = [a for a in self.attrs.get(OBJECT, []) if a["attr"] == attr]
        est, claims = [], []
        for a in rows:
            ok, why = _source_established(self.store, a)
            (est if ok else claims).append((a["value"], why))
        vals = sorted({v for v, _ in est})
        if len(vals) > 1:
            return None, "источники противоречат: " + "; ".join(f"{v} ({w})" for v, w in est), \
                f"{target}.{attr}: противоречивые значения {vals}", False
        if vals:
            return vals[0], "; ".join(w for v, w in est if v == vals[0]), None, False
        if wt:
            default = (self.types.get(wt) or {}).get("defaults", {}).get(attr)
        else:
            default = self.prof.get("object_defaults", {}).get(attr) if target == OBJECT else None
        if default is not None:
            if any(v != str(default) for v, _ in claims):
                return None, f"типовое «{default}» противоречит заявленному без подтверждения: " + \
                    "; ".join(f"{v} ({w})" for v, w in claims), f"{target}.{attr}: заявлено иное, чем в профиле", False
            if wt_ok and self.mapping:
                return str(default), "типовое значение утверждённого профиля", None, True
            return None, f"типовое «{default}» (профиль не утверждён или вид не подтверждён)", None, True
        if claims:
            return None, "заявлено без подтверждения: " + "; ".join(f"{v} ({w})" for v, w in claims), None, False
        return None, "не установлено", None, False


def _cond(c, val):
    v = c["value"]
    if c["op"] == "eq":
        return val == str(v)
    if c["op"] == "ne":
        return val != str(v)
    if c["op"] == "in":
        return val in [str(x) for x in v]
    return val not in [str(x) for x in v]


def _explicit(ctx, rule, tkey, wt):
    """-> [(источник, пункт, действителен?, пояснение)] пунктов явных источников для строки."""
    out = []
    for s in ctx.sources:
        valid, why = True, f"{s['kind']} {s['ref']}"
        if not _doc_exists(ctx.store, s["lineage_key"]):
            valid, why = False, f"{why}: документа источника нет в описи"
        elif role_of(ctx.store, s["actor"]) != "engineer":
            valid, why = False, f"{why}: загружен без роли инженера"
        elif s["kind"] == "перечень_ИД" and not (s["approved_by"] and s["approved_date"]):
            valid, why = False, f"{why}: утверждение заказчиком не подтверждено (нет утвердившего лица и даты)"
        for it in json.loads(s["items_json"]):
            if it["doc_kind"] != rule["doc_kind"]:
                continue
            if it.get("target") and it["target"] != tkey:
                continue
            if it.get("work_type") and it["work_type"] != wt:
                continue
            out.append((s, it, valid, why))
    return out


def _decision(ctx, rk, rule):
    d = ctx.store.one("SELECT * FROM mx_decision WHERE row_key=? AND status='действует' ORDER BY id DESC LIMIT 1", (rk,))
    if not d:
        return None, ""
    if role_of(ctx.store, d["actor"]) != "engineer":
        return None, f"решение «{d['actor']}» без действующей роли инженера не учитывается"
    if d["fp"] != _rule_sha(rule):
        return None, "правило профиля изменено после решения инженера — решение требует пересмотра"
    return d, ""


def _composition(ctx, rule, dates):
    from . import norms as N
    c = rule.get("composition")
    if not c:
        return None
    try:
        cid = N.clause_id(ctx.store, c["doc"], c.get("part", ""), c["no"])
    except PtoError as e:
        return {"ref": f"{c['doc']} {c.get('part', '')} п. {c['no']}", "B": 0, "notes": [str(e)]}
    lv = N.clause_level(ctx.store, cid, dates, ctx.prof["scope"])
    return {"ref": lv["ref"], "B": lv["B"], "notes": lv["notes"], "edition": (lv["version"] or {}).get("label")}


def _presence(ctx, rk, rule):
    """Наличие документа по строке. Предположительная связь (по названию, без роли инженера, вид документа не
    установлен) строку не закрывает и даёт вопрос о подтверждении содержания и связи; документ несовместимого вида
    связь не создаёт; подтверждённое инженером отсутствие не скрывается предположением — это противоречие."""
    recs = ctx.presence.get(rk, [])
    absent = [p for p in recs if p["status"] == "подтверждено_отсутствие" and role_of(ctx.store, p["actor"]) == "engineer"]
    firm, tentative, wrong, qs = [], [], [], []
    for p in recs:
        if p["status"] != "предоставлен" or not _doc_exists(ctx.store, p["lineage_key"]):
            continue
        fit, dt = doc_kind_fit(ctx.store, p["lineage_key"], rule)
        lin = p["lineage_key"]
        if fit == "несовместим":
            wrong.append(lin)
            qs.append(f"Связь «{lin}» (вид «{dt}») со строкой {rk} отклонена: вид документа несовместим с "
                      f"«{rule['doc_kind']}»")
        elif fit == "не_установлен":
            tentative.append(p)
            qs.append(f"Уточнить вид документа «{lin}» (в описи: «{dt or 'не установлен'}»; для сводного PDF — "
                      f"указать логический документ) и подтвердить его связь со строкой {rk}")
        elif p["link_basis"] in ("инженер", "реестр_ИД") and role_of(ctx.store, p["actor"]) == "engineer":
            firm.append(p)
        else:
            tentative.append(p)
            qs.append(f"Подтвердить содержание документа «{lin}» и его относимость к «{rule['title']}» по строке {rk} "
                      f"(связь предположена по названию)")
    note = f"; отклонены документы несовместимого вида: {', '.join(wrong)}" if wrong else ""
    last_absent = absent[-1] if absent else None
    if firm and (not last_absent or firm[-1]["id"] > last_absent["id"]):
        why = "связь документа со строкой подтверждена (" + ", ".join(sorted({p["link_basis"] for p in firm})) + ")"
        if last_absent:
            why += f"; ранее подтверждённое отсутствие ({last_absent['ref']}) снято более поздней записью инженера"
        return {"status": "предоставлен", "docs": [p["lineage_key"] for p in firm], "reason": why + note,
                "questions": [q for q in qs if "отклонена" in q]}
    if last_absent:
        base = {"status": "подтверждено_отсутствие", "docs": [],
                "reason": f"{last_absent['reason']} (источник: {last_absent['ref']}; {last_absent['actor']})" + note}
        later = [p["lineage_key"] for p in firm] + [p["lineage_key"] for p in tentative]
        if later:
            base["conflict"] = True
            base["candidates"] = later
            base["reason"] = ("противоречие: отсутствие подтверждено инженером, но к строке привязан(ы) " +
                              ", ".join(later) + " — разрешить по новым доказательствам (содержание, дата, связь с "
                              "работой); " + base["reason"])
            qs.append(f"Разрешить противоречие по строке {rk}: подтверждённое отсутствие ({last_absent['ref']}) и "
                      f"документ(ы) {', '.join(later)}")
        base["questions"] = qs
        return base
    if tentative:
        return {"status": "предоставлен_связь_не_подтверждена", "docs": [p["lineage_key"] for p in tentative],
                "reason": "документ предположительно относится к строке; содержание и связь с работой не подтверждены — "
                          "это не доказательство наличия и не основание считать документ отсутствующим" + note,
                "questions": qs}
    if ctx.unclassified:
        return {"status": "не_установлено", "docs": [], "questions": qs,
                "reason": f"в описи есть документы ИД без установленного вида ({len(ctx.unclassified)}) — "
                          f"документ может быть среди них" + note}
    return {"status": "не_предоставлен_для_проверки", "docs": [], "questions": qs,
            "reason": "в предоставленном комплекте не найден; это не доказывает, что документ не оформлен" + note}


def _set_presence(ctx, out, rule):
    out["presence"] = _presence(ctx, out["row"], rule)
    out["questions"] += [q for q in out["presence"]["questions"] if q not in out["questions"]]


def _row(ctx, rule, tkey):
    t = ctx.targets.get(tkey)
    rk = f"{rule['key']}|{tkey}"
    out = {"row": rk, "rule": rule["key"], "doc_kind": rule["doc_kind"], "title": rule["title"], "target": tkey,
           "target_name": t["name"] if t else "объект", "work_type": None, "requirement": "требуется_выяснить",
           "confidence": "низкая", "basis": None, "conditions": [], "exceptions": [], "reasons": [], "questions": [],
           "disputes": [], "explicit": [], "norm_refs": rule.get("norm_refs", []), "notes": rule.get("notes", "")}
    wt, wt_ok = None, True
    if t:
        ok, why = _source_established(ctx.store, t)
        if not ok:
            out["reasons"].append(f"наличие работы на объекте не подтверждено: {why}")
            out["questions"].append(f"Подтвердить выполнение «{t['name']}» по РД/ОЖР/смете")
        wt, wt_ok, why = ctx.work_type(t)
        out["work_type"] = wt
        out["reasons"].append(why)
        if not wt_ok:
            out["questions"].append(f"Подтвердить вид работы «{t['name']}» → «{wt or '?'}»")
        exists_ok = ok
    else:
        # документ уровня объекта: на объекте должна быть хотя бы одна работа, подтверждённая источником
        exists_ok = any(_source_established(ctx.store, w)[0] for w in ctx.targets.values() if w["kind"] == "работа")
        if not exists_ok:
            out["reasons"].append("ни одна работа объекта не подтверждена источником (только названия)")
    dates = sorted(set(_dates(ctx.store, tkey) if t else []) | set(_dates(ctx.store, OBJECT))) if t else _dates(ctx.store, OBJECT)
    out["dates"] = dates
    states, defaults_used = [], False
    for c in rule.get("conditions", []):
        val, src, dispute, typ = ctx.value(tkey, c["attr"], wt, wt_ok)
        st = "не_установлено" if val is None else ("выполнено" if _cond(c, val) else "не_выполнено")
        defaults_used |= typ and val is not None
        out["conditions"].append({"attr": c["attr"], "need": f"{c['op']} {c['value']}", "value": val, "source": src,
                                  "state": st, "why": c.get("why", "")})
        if dispute:
            out["disputes"].append(dispute)
        if st == "не_установлено":
            out["questions"].append(c.get("question") or f"Установить «{c['attr']}» для «{out['target_name']}»")
        states.append(st)
    exc = []
    for c in rule.get("exceptions", []):
        val, src, dispute, typ = ctx.value(tkey, c["attr"], wt, wt_ok)
        hit = val is not None and _cond(c, val)
        out["exceptions"].append({"attr": c["attr"], "need": f"{c['op']} {c['value']}", "value": val, "source": src,
                                  "state": "действует" if hit else ("не_действует" if val is not None else "не_установлено"),
                                  "why": c.get("why", "")})
        if dispute:
            out["disputes"].append(dispute)
        exc.append(hit)
    comp = _composition(ctx, rule, dates)
    out["composition"] = comp
    expl = _explicit(ctx, rule, tkey, wt)
    out["explicit"] = [{"source": s["key"], "kind": s["kind"], "required": it.get("required", True), "valid": v,
                        "why": w, "note": it.get("note", "")} for s, it, v, w in expl]
    req_ex = [(s, it) for s, it, v, w in expl if v and it.get("required", True)]
    not_ex = [(s, it) for s, it, v, w in expl if v and not it.get("required", True)]
    for s, it, v, w in expl:
        if not v:
            out["reasons"].append("явный источник не учитывается: " + w)
    # нормативное требование доказано: условия выполнены, исключений нет, работа и вид подтверждены, пункт состава B3
    B_norm = comp["B"] if comp else 0
    norm_req = bool(states and all(x == "выполнено" for x in states) and not any(exc)
                    and not rule.get("explicit_only") and exists_ok and wt_ok and B_norm >= 3)
    norm_basis = {"type": "сам_документ", "ref": comp["ref"], "B": B_norm, "edition": comp.get("edition"),
                  "defaults": defaults_used} if norm_req else None
    dec, dwhy = _decision(ctx, rk, rule)
    if dwhy:
        out["reasons"].append(dwhy)
    # 1. решение инженера по строке — уровень основания по проверяемой ссылке, а не автоматически B3
    if dec:
        db = _dec_basis(dec)
        dB, dver = _decision_level(ctx, dec, db, dates)
        exok, exwhy = (_exception_check(ctx, dec, db, rule, tkey, wt, wt_ok, dates)
                       if dec["decision"] == "не_требуется" else (True, ""))
        dbasis = {"path": "решение инженера", "type": dec["basis_type"], "ref": db["ref"], "doc": db["doc"],
                  "clause": db["clause"], "B": dB, "verified": dver, "by": dec["actor"], "reason": dec["reason"]}
        if dec["decision"] == "не_требуется":
            dbasis.update({"quote": db["quote"], "applies_to": db["applies_to"], "condition": db["condition"],
                           "page": db["page"], "exception": exwhy})
        override = dB is not None and dB >= 3 and dec["basis_type"] in NORM_BASES and exok
        if dec["decision"] == "не_требуется" and norm_req and not defaults_used and not override:
            # условия нормы установлены документами (не типовыми значениями): отменить требование может только
            # норма-исключение B3; иначе конфликт сохраняется до обоснованного разрешения
            out["requirement"], out["confidence"] = "требуется_выяснить", "низкая"
            out["basis"] = {"path": "конфликт источников", "B": None, "norm": norm_basis, "decision": dbasis}
            out["disputes"].append(f"решение инженера «не требуется» ({dec['basis_type'] or 'без вида основания'}: "
                                   f"{db['ref'] or '—'}) противоречит требованию {comp['ref']} (B{B_norm}, условия "
                                   f"установлены документами) — нужно основание-исключение из нормы")
            out["questions"].append(f"Разрешить конфликт по строке {rk}: решение «не требуется» без нормативного "
                                    f"исключения против требования {comp['ref']}")
            if not exok:
                out["reasons"].append(f"исключение не подтверждено: {exwhy}")
            _set_presence(ctx, out, rule)
            return out
        if dec["decision"] == "не_требуется" and not exok:
            # R04: заявленное исключение не подтверждено содержанием источника — документ не объявляется ненужным
            out["requirement"], out["confidence"] = "требуется_выяснить", "низкая"
            out["basis"] = {"path": "исключение не подтверждено", "B": None, "norm": norm_basis, "decision": dbasis}
            out["reasons"].append(f"решение «не требуется» не принято: {exwhy}")
            out["questions"].append(f"Подтвердить исключение по строке {rk}: {exwhy}")
            _set_presence(ctx, out, rule)
            return out
        out["requirement"] = dec["decision"]
        out["confidence"] = "высокая" if dB is not None and dB >= 3 else "средняя"
        out["basis"] = dbasis
        if dB is None or dB < 3:
            out["reasons"].append(f"основание решения инженера не подтверждено ({dver}) — уровень основания не B3")
        if dec["decision"] == "не_требуется" and norm_req:
            out["reasons"].append("решение инженера по документу снимает требование, основанное на типовых значениях "
                                  "профиля" if not override else "решение инженера — по норме-исключению B3")
        out["questions"] = []
        _set_presence(ctx, out, rule)
        return out
    # 2. явный источник (перечень ИД / проект / договор / согласование)
    if req_ex and not_ex:
        out["disputes"].append("явные источники противоречат: " + ", ".join(s["key"] for s, _ in req_ex + not_ex))
    elif req_ex:
        s, it = req_ex[0]
        out["requirement"], out["confidence"] = "требуется", "высокая"
        out["basis"] = {"path": "явный источник", "type": s["kind"], "ref": f"{s['ref']} ({s['key']})", "B": 3,
                        "note": it.get("note", "")}
        if "не_выполнено" in states or any(exc):
            out["disputes"].append("явный источник требует документ, хотя по условиям профиля он не нужен — проверить")
        out["questions"] = [q for q in out["questions"] if not q.startswith("Установить")]
        _set_presence(ctx, out, rule)
        return out
    elif not_ex:
        s, it = not_ex[0]
        neg = {"path": "явный источник", "type": s["kind"], "ref": f"{s['ref']} ({s['key']})", "B": 3,
               "note": it.get("note", "")}
        if norm_req:
            # отрицательный пункт перечня не снимает доказанное нормативное требование (B3, условия выполнены):
            # конфликт источников разрешает инженер — решением по строке с юридическим основанием
            out["requirement"], out["confidence"] = "требуется_выяснить", "низкая"
            out["basis"] = {"path": "конфликт источников", "B": None, "norm": norm_basis, "negative": neg}
            out["disputes"].append(f"нормативное требование ({comp['ref']}, B{B_norm}, условия выполнены) и пункт "
                                   f"«не требуется» в {s['kind']} {s['ref']} противоречат — перечень не отменяет "
                                   f"требование нормы автоматически")
            out["questions"].append(f"Разрешить конфликт по строке {rk}: требование {comp['ref']} и исключение в "
                                    f"{s['ref']} — решение по строке с основанием")
            _set_presence(ctx, out, rule)
            return out
        out["requirement"], out["confidence"] = "не_требуется", "высокая"
        out["basis"] = neg
        if all(x == "выполнено" for x in states) and states:
            out["disputes"].append("условия профиля выполнены, но явный источник документ не требует — проверить")
        _set_presence(ctx, out, rule)
        return out
    # 3. условия правила
    if any(exc):
        out["requirement"], out["confidence"] = "не_требуется", "высокая" if exists_ok else "средняя"
        out["basis"] = {"path": "исключение правила", "B": None}
        out["reasons"].append("действует исключение: " + "; ".join(
            f"{e['attr']} = {e['value']} ({e['why']})" for e in out["exceptions"] if e["state"] == "действует"))
        out["questions"] = []
    elif "не_выполнено" in states:
        failed = [(c, rc) for c, rc in zip(out["conditions"], rule.get("conditions", [])) if c["state"] == "не_выполнено"]
        out["reasons"].append("условие не выполнено: " + "; ".join(
            f"{c['attr']} = {c['value']} (нужно {c['need']})" for c, _ in failed))
        out["questions"] = [q for q in out["questions"] if not q.startswith("Установить")]
        contract = [s for s in ctx.sources if s["kind"] in ("договор", "перечень_ИД")
                    and _doc_exists(ctx.store, s["lineage_key"]) and role_of(ctx.store, s["actor"]) == "engineer"]
        if all(rc.get("if_false") == "выяснить_договор" for _, rc in failed) and not contract:
            # нормативный режим не применяется (например, текущий ремонт), но договор может требовать документ
            out["confidence"] = "низкая"
            out["reasons"].append("нормативный режим правила не применяется; требование возможно только по договору "
                                  "или перечню ИД, которые не загружены")
            out["questions"].append(f"Требует ли договор «{rule['title']}» ({out['target_name']})?")
        else:
            out["requirement"] = "не_требуется"
            out["confidence"] = "средняя" if defaults_used else "высокая"
            out["basis"] = {"path": "условие не выполнено", "B": None}
    elif rule.get("explicit_only"):
        complete = [s for s in ctx.sources if s["kind"] == "перечень_ИД" and s["complete"]
                    and _doc_exists(ctx.store, s["lineage_key"]) and s["approved_by"] and s["approved_date"]]
        if complete and "не_установлено" not in states:
            out["requirement"], out["confidence"] = "не_требуется", "средняя"
            out["basis"] = {"path": "нет в утверждённом полном перечне ИД", "type": "перечень_ИД",
                            "ref": complete[0]["ref"], "B": None}
        else:
            out["questions"].append(rule.get("question") or
                                    f"Требуется ли «{rule['title']}»: нужен утверждённый перечень ИД, проект или договор")
            out["reasons"].append("документ требуется только по явному источнику (перечень ИД, проект, договор)")
    elif "не_установлено" in states or not states:
        out["reasons"].append("условия требуемости установлены не полностью")
        out["confidence"] = "средняя" if all(c["state"] != "не_установлено" or "типовое" in c["source"]
                                             for c in out["conditions"]) else "низкая"
    else:
        B = comp["B"] if comp else 0
        if not exists_ok or not wt_ok:
            out["reasons"].append("условия выполнены, но наличие или вид работы не подтверждены")
            out["confidence"] = "средняя"
        elif B >= 3:
            out["requirement"] = "требуется"
            out["confidence"] = "средняя" if defaults_used else "высокая"
            out["basis"] = {"path": "условия правила", "type": "сам_документ", "ref": comp["ref"], "B": B,
                            "edition": comp.get("edition"), "defaults": defaults_used}
        else:
            out["confidence"] = "средняя"
            out["reasons"].append(f"условия выполнены, но основание {comp['ref'] if comp else '—'} B{B} "
                                  f"(нужно B3: применимость пункта состава к области профиля)")
            out["questions"].append("Утвердить профиль (применимость пунктов состава ИД)")
    if out["disputes"]:
        out["requirement"] = "требуется_выяснить"
        out["confidence"] = "низкая"
    _set_presence(ctx, out, rule)
    return out


def _targets_for(ctx, rule):
    if rule["applies"] == "объект":
        works = [t for t in ctx.targets.values() if t["kind"] == "работа"]
        need = rule.get("when_any_work_types")
        if need:
            works = [t for t in works if ctx.work_type(t)[0] in need]
        return [OBJECT] if works else []
    kind = "работа" if rule["applies"] == "работа" else "материал"
    return [t["key"] for t in ctx.targets.values() if t["kind"] == kind and ctx.work_type(t)[0] in rule["work_types"]]


def build(store, prof_key=None):
    """-> {"строки", "без_вида", "сводка", "профиль"} — матрица по текущему состоянию."""
    ctx = _Ctx(store, prof_key)
    rows = []
    for rule in ctx.prof["rules"]:
        for tk in _targets_for(ctx, rule):
            rows.append(_row(ctx, rule, tk))
    untyped = []
    for t in ctx.targets.values():
        wt, ok, why = ctx.work_type(t)
        if not wt:
            untyped.append({"target": t["key"], "name": t["name"], "why": why,
                            "question": f"Определить вид работы «{t['name']}» — строки матрицы для неё не строятся"})
    summ = {"строк": len(rows), "требуется": 0, "не_требуется": 0, "требуется_выяснить": 0}
    pres = {}
    for r in rows:
        summ[r["requirement"]] += 1
        pres[r["presence"]["status"]] = pres.get(r["presence"]["status"], 0) + 1
    summ["наличие"] = pres
    summ["работ_без_вида"] = len(untyped)
    summ["профиль_утверждён"] = bool(ctx.mapping)
    return {"профиль": {"key": ctx.prow["key"], "version": ctx.prow["version"], "sha": ctx.prow["sha"],
                        "утверждение": "действует" if ctx.mapping else ctx.appr_why},
            "строки": rows, "без_вида": untyped, "форматы": formats(store, ctx), "сводка": summ}


def row(store, row_key):
    ctx = _Ctx(store)
    rule, tk = _split_row(store, row_key)
    if tk != OBJECT and tk not in ctx.targets:
        return None
    return _row(ctx, rule, tk)


def row_fp(r):
    if not r:
        return None
    extra = {"conflict": True} if r["presence"].get("conflict") else {}
    return sha256_text(canon({"req": r["requirement"], "basis": r["basis"], "presence": r["presence"]["status"],
                              "conds": [(c["attr"], c["value"], c["state"]) for c in r["conditions"]], **extra}))


# ---------------------------------------------------------------- замечания «отсутствует»
def proposals(store):
    m = build(store)
    out = []
    for r in m["строки"]:
        st = r["presence"]["status"]
        if r["requirement"] != "требуется" or st not in ("не_предоставлен_для_проверки", "подтверждено_отсутствие",
                                                         "предоставлен_связь_не_подтверждена"):
            continue
        if r["presence"].get("conflict"):
            q, state = r["presence"]["reason"], "противоречие сведений о наличии"
        elif st == "подтверждено_отсутствие":
            q, state = "", "отсутствует (подтверждено)"
        elif st == "предоставлен_связь_не_подтверждена":
            q = (f"Подтвердить, что {', '.join(r['presence']['docs'])} — {r['title'].lower()} именно по "
                 f"«{r['target_name']}» (содержание и связь с работой)")
            state = "предоставлен, связь не подтверждена"
        else:
            q = f"Предоставить {r['title'].lower()} ({r['target_name']}) или подтвердить, что документ не оформлялся"
            state = "не предоставлен для проверки"
        out.append({"rule": RULE, "kind": "missing_doc",
                    "anchor": {"rule": RULE, "lineages": [], "field": r["row"], "subject": r["target"],
                               "attribute": r["doc_kind"], "ctx": ""},
                    "facts": [], "evidence": [], "text_blocks": [], "basis_id": None, "conclusion": "C-det",
                    "priority": "техническое", "audience": "подрядчик",
                    "title": f"{r['title']}: {r['target_name']} — {state}",
                    "question": q, "fix_text": "", "fix_values": [], "series_key": f"{r['doc_kind']}|{RULE}",
                    "notes": [f"основание требуемости: {r['basis']}"], "docversions": [],
                    "mx": {"row": r["row"], "fp": row_fp(r)}})
    return out


def gate(store, p):
    """Класс наблюдения MX_ABSENT по ТЕКУЩЕЙ матрице (вызывается из gates.evaluate)."""
    r = row(store, p["mx"]["row"])
    if not r:
        return "ОТКЛОНЕНО", ["строка матрицы больше не существует"]
    if r["requirement"] != "требуется":
        return "ОТКЛОНЕНО", [f"требуемость документа не установлена ({r['requirement']}): замечание не выдаётся"]
    st = r["presence"]["status"]
    B = (r["basis"] or {}).get("B") or 0
    if r["presence"].get("conflict"):
        return "ВОПРОС", [r["presence"]["reason"] + " — замечание о нарушении не выдаётся до разрешения противоречия"]
    if st == "предоставлен_связь_не_подтверждена":
        return "ВОПРОС", ["документ предоставлен, но его содержание и связь со строкой не подтверждены "
                          f"({', '.join(r['presence']['docs'])}); документ не объявляется отсутствующим"]
    if st == "подтверждено_отсутствие" and B >= 3 and r["confidence"] == "высокая":
        return "НАРУШЕНИЕ", [f"документ требуется ({r['basis']['path']}: {r['basis'].get('ref', '')}), "
                             f"отсутствие подтверждено: {r['presence']['reason']}"]
    if st == "подтверждено_отсутствие":
        return "ВОПРОС", ["отсутствие подтверждено, но требуемость основана на типовых значениях профиля "
                          f"(уверенность «{r['confidence']}»): подтвердите характеристики работы по РД или решением по "
                          "строке — замечание о нарушении не выдаётся"]
    if st in ("не_предоставлен_для_проверки", "подтверждено_отсутствие"):
        return "ВОПРОС", ["документ не предоставлен для проверки — отсутствие не доказано; запросить документ"]
    return "ОТКЛОНЕНО", [f"наличие: {st}"]


def verify_absent(store, anchor):
    """Повторная проверка замечания MX_ABSENT (resolution.verify). УСТРАНЕНО — только документ предоставлен (связь
    подтверждена) или «не требуется» по достоверному основанию (высокая уверенность, без противоречий). Строка больше
    не строится (изменены профиль, сопоставление, перечень работ) или требуемость стала неопределённой —
    НЕ_ДОКАЗАНО: замечание не закрывается, а ждёт повторной проверки."""
    try:
        ctx = _Ctx(store)
        rule, tk = _split_row(store, anchor["field"])
    except PtoError as e:
        return "НЕ_ДОКАЗАНО", f"строка {anchor['field']} не вычисляется ({e}) — устранение не проверено"
    if (tk != OBJECT and tk not in ctx.targets) or tk not in _targets_for(ctx, rule):
        return "НЕ_ДОКАЗАНО", (f"строка {anchor['field']} больше не строится (изменены профиль, сопоставление вида "
                               f"работ или перечень работ) — устранение причины замечания не доказано")
    r = _row(ctx, rule, tk)
    if r["presence"]["status"] == "предоставлен":
        return "УСТРАНЕНО", "документ предоставлен: " + ", ".join(r["presence"]["docs"])
    if r["requirement"] == "не_требуется":
        if r["confidence"] == "высокая" and not r["disputes"]:
            return "УСТРАНЕНО", f"документ не требуется: {r['basis']['path']} " + (r["basis"].get("ref") or "")
        return "НЕ_ДОКАЗАНО", (f"«не требуется» установлено с уверенностью «{r['confidence']}»"
                               + (f", противоречия: {'; '.join(r['disputes'])}" if r["disputes"] else "")
                               + " — подтвердить основание исключения")
    if r["requirement"] != "требуется":
        return "НЕ_ДОКАЗАНО", ("требуемость стала неопределённой: "
                               + "; ".join((r["disputes"] or []) + (r["reasons"] or [])[-2:]))
    if r["presence"].get("conflict"):
        return "НЕ_ДОКАЗАНО", r["presence"]["reason"]
    if r["presence"]["status"] in ("не_предоставлен_для_проверки", "подтверждено_отсутствие"):
        return "СОХРАНЯЕТСЯ", r["presence"]["reason"]
    return "НЕ_ДОКАЗАНО", r["presence"]["reason"]


def run(store, actor="система"):
    from .intake import new_run
    props = proposals(store)
    with store.tx("matrix.run", actor):
        rid = new_run(store, "matrix", actor, {"rules": [RULE]}, {"rules": [RULE]})
    return rid, props


# ---------------------------------------------------------------- электронная форма (пп. 4–5 порядка 344/пр)
TEXT_FMT = ("doc", "docx", "odt")
PURPOSES = ("текст_без_формул", "текст_с_формулами_или_графикой", "графика", "цифровая_информационная_модель",
            "инженерная_цифровая_модель_местности")


def _doc_files(store, lin):
    rows = store.q("SELECT s.rel_path FROM document d JOIN docversion v ON v.id=d.current_dv "
                   "JOIN docloc l ON l.docversion_id=v.id JOIN fversion f ON f.id=l.fversion_id "
                   "JOIN source s ON s.id=f.source_id WHERE d.lineage_key=?", (lin,))
    return sorted({r["rel_path"] for r in rows})


def _sniff(store, rel):
    """Вид содержимого файла исходной папки (первые 64 КБ, только чтение): ifc | landxml | None."""
    from pathlib import Path
    try:
        with open(Path(store.meta("object_root")) / rel, "rb") as fh:
            head = fh.read(65536).decode("utf-8", errors="replace")
    except OSError:
        return None
    if head.lstrip().startswith("ISO-10303-21") and re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'IFC", head, re.I):
        return "ifc"
    if re.search(r"<\s*(?:\w+:)?LandXML\b", head):
        return "landxml"
    return None


def formats(store, ctx=None):
    """Проверка формата файлов ИД в электронной форме. Цифровая модель или IFC/LandXML по дате работ НЕ требуются:
    проверяется только назначение файла, фактическая форма ведения и редакция п. 5 на юридически значимую дату."""
    from . import norms as N
    ctx = ctx or _Ctx(store)
    out = []
    form, fsrc, _, _ = ctx.value(OBJECT, "форма_ведения_ИД", None, False)
    for d in store.q("SELECT lineage_key FROM document WHERE layer='ИД' ORDER BY lineage_key"):
        lin = d["lineage_key"]
        r = {"document": lin, "files": _doc_files(store, lin), "status": "не_применимо", "reasons": []}
        dform, dsrc, _, _ = ctx.value(lin, "форма", None, False)
        f = dform or ({"электронная": "электронный_документ", "бумажная": "бумажный"}.get(form) if form else None)
        if f != "электронный_документ":
            r["reasons"].append("документ на бумажном носителе — пп. 4–5 не применяются" if f else
                                "форма «электронный документ» не установлена — файл (скан) по пп. 4–5 не проверяется")
            out.append(r)
            continue
        date, _, _, _ = ctx.value(lin, "дата_документа", None, False)
        purpose, _, _, _ = ctx.value(lin, "назначение_файла", None, False)
        xml, _, _, _ = ctx.value(lin, "xml_схема", None, False)
        if xml is None:
            xml, _, _, _ = ctx.value(OBJECT, "xml_схема", None, False)
        exts = sorted({p.rsplit(".", 1)[-1].lower() for p in r["files"] if "." in p})
        r.update({"date": date, "purpose": purpose, "xml_schema": xml, "ext": exts})
        if not date:
            r["status"] = "требуется_выяснить"
            r["reasons"].append("юридически значимая дата документа (подписания) не установлена — редакция п. 5 не выбирается")
            out.append(r)
            continue
        if xml is None:
            r["status"] = "требуется_выяснить"
            r["reasons"].append("наличие xml-схемы для вида документа на дату не установлено (п. 4–5)")
            out.append(r)
            continue
        if xml == "есть":
            r["status"] = "соответствует" if exts == ["xml"] else "требуется_выяснить"
            r["reasons"].append("при размещённой xml-схеме — формат xml (п. 4)" +
                                ("" if exts == ["xml"] else f"; файлы {exts}: проверить, введена ли схема в действие на дату"))
            out.append(r)
            continue
        try:
            cid = N.clause_id(store, "344/пр", "порядок", "5")
            v, status, why = N.select_version(store, cid, [date])
        except PtoError as e:
            v, status, why = None, "ОШИБКА", str(e)
        if status != "ОДНОЗНАЧНО":
            r["status"] = "требуется_выяснить"
            r["reasons"].append(f"редакция п. 5 на {date}: {why}")
            out.append(r)
            continue
        text = v["text"]
        r["edition"] = v["label"]
        if purpose is None:
            r["status"] = "требуется_выяснить"
            r["reasons"].append("назначение файла (текст, графика, цифровая модель) не установлено")
        elif purpose in ("текст_без_формул",):
            ok = all(e in TEXT_FMT + ("pdf",) for e in exts) and exts
            r["status"] = "соответствует" if ok else "требуется_выяснить"
            r["reasons"].append("п. 5 «а»/«б»: doc, docx, odt (или pdf)")
        elif purpose in ("текст_с_формулами_или_графикой", "графика"):
            r["status"] = "соответствует" if exts == ["pdf"] else "требуется_выяснить"
            r["reasons"].append("п. 5 «б»: pdf")
        elif purpose in ("цифровая_информационная_модель", "инженерная_цифровая_модель_местности"):
            item = "в)" if purpose == "цифровая_информационная_модель" else "г)"
            if {"в)": "в) ifc", "г)": "г) landxml"}[item] not in text.lower():
                r["status"] = "не_применимо"
                r["reasons"].append(f"редакция п. 5 «{v['label']}» на {date} не содержит подпункта «{item[0]}» — "
                                    f"формат цифровой модели этим пунктом не установлен; модель не требуется")
            else:
                # формат определяется по содержимому файла (только чтение), а не по расширению
                kinds = {_sniff(store, p) for p in r["files"]}
                want = "ifc" if item == "в)" else "landxml"
                r["content"] = sorted(k or "не_распознан" for k in kinds)
                if kinds == {want}:
                    r["status"] = "соответствует"
                    r["reasons"].append(f"п. 5 «{item[0]}»: содержимое файла — {want.upper()}")
                else:
                    r["status"] = "требуется_выяснить"
                    r["reasons"].append(f"п. 5 «{item[0]}»: {want.upper()} или иной формат данных с открытой "
                                        f"спецификацией; содержимое {r['content']}, расширения {exts} — открытость "
                                        f"спецификации формата проверяет инженер")
        else:
            r["status"] = "требуется_выяснить"
            r["reasons"].append(f"назначение «{purpose}» не из {PURPOSES}")
        out.append(r)
    return out


# ---------------------------------------------------------------- выгрузка
CSV_FIELDS = ("строка", "вид_документа", "документ", "работа", "вид_работы", "требуемость", "уверенность", "основание",
              "уровень_B", "условия", "исключения", "наличие", "документы", "причины", "вопросы", "спорное")


def _flat(r):
    b = r["basis"] or {}
    return {"строка": r["row"], "вид_документа": r["doc_kind"], "документ": r["title"], "работа": r["target_name"],
            "вид_работы": r["work_type"] or "", "требуемость": r["requirement"], "уверенность": r["confidence"],
            "основание": " — ".join(str(x) for x in (b.get("path"), b.get("type"), b.get("ref")) if x),
            "уровень_B": "" if b.get("B") is None else f"B{b['B']}",
            "условия": "; ".join(f"{c['attr']} {c['need']}: {c['value'] or '—'} [{c['state']}] ({c['source']})"
                                 for c in r["conditions"]),
            "исключения": "; ".join(f"{e['attr']}: {e['state']}" for e in r["exceptions"]),
            "наличие": r["presence"]["status"], "документы": ", ".join(r["presence"]["docs"]),
            "причины": "; ".join(r["reasons"] + [r["presence"]["reason"]]), "вопросы": "; ".join(r["questions"]),
            "спорное": "; ".join(r["disputes"])}


def export(m, out_dir):
    """matrix.json (полная), matrix.csv (по строкам), matrix.md (для инженера: требуется / выяснить / не требуется,
    спорные случаи, электронная форма)."""
    from pathlib import Path
    from .util import write_csv, write_json, atomic_write_bytes
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "matrix.json", m)
    write_csv(out / "matrix.csv", [_flat(r) for r in m["строки"]], CSV_FIELDS)
    sm = m["сводка"]
    L = [f"# Матрица комплектности ИД — профиль {m['профиль']['key']} ({m['профиль']['version']})", "",
         f"Утверждение профиля: {m['профиль']['утверждение']}. Строк: {sm['строк']}; требуется — {sm['требуется']}, "
         f"не требуется — {sm['не_требуется']}, выяснить — {sm['требуется_выяснить']}. Наличие: " +
         ", ".join(f"{k} — {v}" for k, v in sorted(sm["наличие"].items())) + ".", "",
         "Отсутствие документа в предоставленном комплекте не означает, что он не оформлен: «не предоставлен для "
         "проверки» — запрос документа, а не нарушение.", ""]
    for req, head in (("требуется", "Требуется (с основанием)"), ("требуется_выяснить", "Требуется выяснить"),
                      ("не_требуется", "Не требуется (с причиной)")):
        rows = [r for r in m["строки"] if r["requirement"] == req]
        L += [f"## {head} — {len(rows)}", "",
              "| Строка | Документ | Работа | Уверенность | Основание / причина | Наличие |", "|---|---|---|---|---|---|"]
        for r in rows:
            f = _flat(r)
            why = f["основание"] + (f" ({f['уровень_B']})" if f["уровень_B"] else "")
            if req != "требуется":
                why = "; ".join(r["reasons"][-2:] + r["questions"][:2]) or why
            L.append(f"| {r['row']} | {r['title']} | {r['target_name']} | {r['confidence']} | "
                     f"{why.replace('|', '/')} | {r['presence']['status']} |")
        L.append("")
    disp = [r for r in m["строки"] if r["disputes"]]
    L += [f"## Спорные случаи — на решение инженера ({len(disp) + len(m['без_вида'])})", ""]
    L += [f"- {r['row']}: " + "; ".join(r["disputes"]) for r in disp]
    L += [f"- {u['target']} «{u['name']}»: {u['why']}" for u in m["без_вида"]]
    L += ["", "## Электронная форма (пп. 4–5 порядка 344/пр)", "", "| Документ | Файлы | Статус | Пояснение |",
          "|---|---|---|---|"]
    for f in m["форматы"]:
        L.append(f"| {f['document']} | {', '.join(f['files'])} | {f['status']} | {'; '.join(f['reasons'])} |")
    atomic_write_bytes(out / "matrix.md", ("\n".join(L) + "\n").encode("utf-8"))
    return {"json": str(out / "matrix.json"), "csv": str(out / "matrix.csv"), "md": str(out / "matrix.md")}
