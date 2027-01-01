"""Объекты проверки, словарь эквивалентов, текстовые блоки, доказательства и факты.

Ось F (достоверность извлечённого факта) ВЫЧИСЛЯЕТСЯ по доказательствам и их ПРОИСХОЖДЕНИЮ (P0.2.1, provenance.py),
а не принимается на веру:
  F0 — нет доказательства, с которым значение согласуется (или привязка доказательства не подтверждается);
  F1 — одно чтение; любое чтение моделью или без зарегистрированного запуска читателя (источник agent);
  F2 — два НЕЗАВИСИМЫХ инструментальных запуска одного места (разные инструменты и разные источники чтения:
       текстовый слой + изображение), либо родной цифровой текст (DOCX/XLSX) зарегистрированного запуска;
  F3 — сверено с оригиналом участником с ролью инженера (источник human).
Отметка ВИДИМОСТЬ_ПРОВЕРЕНА уровень не повышает: видимость текстового слоя доказывается согласным чтением
изображения того же места независимым запуском. Заявленный уровень (поле F манифеста) может только понизить
вычисленный. Текстовый слой с флагом LAYER_MISMATCH исключается из доказательств полностью.
Ось L (связь значения с объектом): L2 — только при указанном основании связи из перечня LINK_BASES; иначе L1."""
import json
from pathlib import Path
from .util import PtoError, sha256_file
from .normalize import normalize_value, norm_text, norm_code, VALUE_TYPES
from .intake import current_dv, dv_info
from . import provenance as P

METHODS = ("текстовый_слой", "ocr", "визуально_модель", "визуально_модель_слепое", "docx_родной", "xlsx_родной",
           "человек")
NATIVE = {"docx_родной", "xlsx_родной"}
FLAGS = ("LAYER_MISMATCH", "LOW_QUALITY", "PARTIAL", "ВИДИМОСТЬ_ПРОВЕРЕНА", "ЧТЕНИЯ_РАСХОДЯТСЯ")
LINK_BASES = ("код", "номер", "позиция", "таблица_соответствий_утверждена", "одна_графа_документа")
# атрибуты по умолчанию: тип значения, зависимость от периода и вида работ
ATTRIBUTES = {
    "номер_документа": ("code", False, False), "марка": ("code", False, False), "артикул": ("code", False, False),
    "нд": ("standard", False, False), "материал": ("enum", False, False), "количество": ("quantity", True, True),
    "длина": ("quantity", True, True), "диаметр": ("quantity", False, False), "сечение": ("quantity", False, False),
    "дата": ("date", False, False), "срок_действия": ("date", False, False), "изготовитель": ("text", False, False),
    "наименование": ("text", False, False),
}


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def attr_props(attribute, value_type=None):
    t, per, work = ATTRIBUTES.get(attribute, ("text", False, False))
    return (value_type or t), per, work


def add_subject(store, s):
    key = s.get("key")
    if not key:
        raise PtoError("объект без key")
    ex = store.one("SELECT id FROM subject WHERE key=?", (key,))
    if ex:
        return ex["id"]
    sid = store.next_id("subject", "SUB-")
    store.insert("subject", {"id": sid, "key": key, "kind": s.get("kind", ""), "name": s.get("name", key)})
    return sid


def subject_id(store, key):
    r = store.one("SELECT id FROM subject WHERE key=?", (key,))
    if not r:
        raise PtoError(f"объект «{key}» не зарегистрирован")
    return r["id"]


def add_vocab(store, v):
    """Словарь эквивалентов применяется только при указании, кто и когда его утвердил."""
    if not v.get("approved_by") or not v.get("approved_date"):
        raise PtoError(f"словарь «{v.get('attribute')}/{v.get('canonical')}»: не указано, кто и когда утвердил")
    n = 0
    for var in [v["canonical"]] + list(v.get("variants", [])):
        vn = norm_text(var)
        if store.one("SELECT id FROM vocab WHERE attribute=? AND variant_norm=?", (v["attribute"], vn)):
            continue
        store.insert("vocab", {"id": store.next_id("vocab", "VOC-"), "attribute": v["attribute"],
                               "canonical": v["canonical"], "variant_raw": var, "variant_norm": vn,
                               "approved_by": v["approved_by"], "approved_date": v["approved_date"]})
        n += 1
    return n


def vocab_map(store):
    return {(r["attribute"], r["variant_norm"]): r["canonical"] for r in store.q("SELECT * FROM vocab")}


def check_page(store, dv, page, key):
    """Страница доказательства/текста — внутри диапазона документа (страницы считаются от начала документа)."""
    if page is None:
        return
    try:
        pg = int(page)
    except (TypeError, ValueError):
        raise PtoError(f"«{key}»: номер страницы «{page}» не число")
    if pg < 1:
        raise PtoError(f"«{key}»: номер страницы {pg} меньше 1")
    locs = store.q("SELECT page_from, page_to FROM docloc WHERE docversion_id=?", (dv,))
    counts = {l["page_to"] - l["page_from"] + 1 for l in locs if l["page_from"] and l["page_to"]}
    if counts and pg > min(counts):
        raise PtoError(f"«{key}»: страница {pg} вне документа (в документе страниц: {min(counts)})")


def add_text_block(store, b):
    """Текстовый блок. С полем reader_run — блок вывода зарегистрированного запуска (текст сверяется дословно);
    без него — чтение без происхождения (источник agent, не выше F1)."""
    _check_method(b.get("method"), b.get("key"))
    if b["method"] == "человек":
        raise PtoError(f"текстовый блок {b.get('key')}: метод «человек» для блока не поддерживается — сверку с "
                       f"оригиналом вносите доказательством «человек» с verified_by (инженер)")
    flags = list(b.get("flags", []))
    _check_flags(flags, b.get("key"))
    if "ЧТЕНИЯ_РАСХОДЯТСЯ" in flags:
        raise PtoError(f"текстовый блок {b.get('key')}: отметку ЧТЕНИЯ_РАСХОДЯТСЯ ставит только ядро")
    dv = current_dv(store, b["doc"], b.get("vno"))
    check_page(store, dv, b.get("page"), b["key"])
    if store.one("SELECT id FROM text_block WHERE key=?", (b["key"],)):
        raise PtoError(f"текстовый блок «{b['key']}» уже загружен")
    prov = {"source": "agent", "reader_run_id": None, "reader_block_id": None}
    if b.get("reader_run"):
        prov = P.bind_text_block(store, b, dv)
    tid = store.next_id("text_block", "TXT-")
    row = {"id": tid, "key": b["key"], "docversion_id": dv, "page": b.get("page"),
           "zone": b.get("zone", ""), "field_path": b.get("field_path", ""),
           "text_raw": b["text_raw"], "method": b["method"], "F": None, "flags_json": _j(flags), **prov}
    row["F"] = P.text_block_level(store, row)
    store.insert("text_block", row)
    return tid


def add_evidence(store, e, case_dir=None):
    _check_method(e.get("method"), e.get("key"))
    if store.one("SELECT id FROM evidence WHERE key=?", (e["key"],)):
        raise PtoError(f"доказательство «{e['key']}» уже загружено")
    dv = current_dv(store, e["doc"], e.get("vno"))
    if e["method"] in PAGED_METHODS and e.get("page") in (None, ""):
        raise PtoError(f"доказательство {e['key']}: для метода «{e['method']}» обязателен номер страницы")
    if e["method"] == "человек" and not (e.get("verified_by") or "").strip():
        raise PtoError(f"доказательство {e['key']}: для метода «человек» обязательно поле verified_by "
                       f"(кто сверил с оригиналом)")
    check_page(store, dv, e.get("page"), e["key"])
    tb, tb_id, verified = None, None, ""
    if e.get("text_block"):
        tb = store.one("SELECT * FROM text_block WHERE key=?", (e["text_block"],))
        if not tb:
            raise PtoError(f"доказательство {e['key']}: текстовый блок «{e['text_block']}» не найден")
        if tb["docversion_id"] != dv or (e.get("page") is not None and tb["page"] is not None and int(e["page"]) != tb["page"]):
            raise PtoError(f"доказательство {e['key']}: текстовый блок «{e['text_block']}» относится к другому "
                           f"документу, версии или странице")
        if (e.get("zone") or "") != (tb["zone"] or ""):
            raise PtoError(f"доказательство {e['key']}: зона «{e.get('zone', '')}» не совпадает с зоной текстового блока "
                           f"«{tb['zone']}» (цитата одной зоны не подтверждает другую)")
        if e["method"] != tb["method"]:
            raise PtoError(f"доказательство {e['key']}: метод «{e['method']}» не совпадает с методом чтения текстового "
                           f"блока «{tb['method']}» (одно чтение нельзя объявить двумя независимыми)")
        tb_id = tb["id"]
        if not e.get("quote_raw") or e["quote_raw"] not in tb["text_raw"]:
            raise PtoError(f"доказательство {e['key']}: цитата «{e.get('quote_raw', '')}» отсутствует дословно в текстовом "
                           f"блоке «{tb['key']}» — ссылка на блок не подтверждает такую цитату")
        verified = "авто:дословно_в_текстовом_блоке"
    prov = P.derive(store, {**e, "_dv": dv}, tb, e.get("reader_run"))
    verified = verified or prov.pop("quote_verified") or ""
    prov.pop("quote_verified", None)
    crop_sha = ""
    if e.get("crop_path"):
        cp = Path(e["crop_path"])
        if not cp.is_absolute() and case_dir:
            cp = Path(case_dir) / cp
        if not cp.is_file():
            raise PtoError(f"доказательство {e['key']}: вырезка не найдена: {cp}")
        crop_sha = sha256_file(cp)
    eid = store.next_id("evidence", "EV-")
    row = {"id": eid, "key": e["key"], "docversion_id": dv, "page": e.get("page"),
           "zone": e.get("zone", ""), "bbox_json": _j(e.get("bbox")),
           "quote_raw": e.get("quote_raw", ""), "method": e["method"],
           "crop_path": e.get("crop_path", ""), "crop_sha": crop_sha, "text_block_id": tb_id,
           "quote_verified": verified,
           "note": (e.get("note", "") + (f" [сверил: {e['verified_by']}]" if e.get("verified_by") else "")).strip(),
           **prov}
    row["binding_sha"] = P.binding_sha(store, row)
    store.insert("evidence", row)
    return eid


PAGED_METHODS = ("текстовый_слой", "ocr", "визуально_модель", "визуально_модель_слепое")


def fields_compatible(a, b):
    """Поле «п3» совместимо с «п3.материал» (вложенность по точке); пустое — совместимо с любым."""
    if not a or not b:
        return True
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def evidence_field_ok(tb, fact_field, e=None):
    """Блок уровня зоны (field_path пуст или равен зоне) подтверждает любое поле зоны; блок конкретного поля —
    только это поле и вложенные. Без блока — то же по полю самого доказательства (P0.2.1: поле из вывода читателя)."""
    if not tb:
        fp = (e or {}).get("field_path") or ""
        return not fp or fp == ((e or {}).get("zone") or "") or fields_compatible(fp, fact_field)
    if not tb["field_path"] or tb["field_path"] == tb["zone"]:
        return True
    return fields_compatible(tb["field_path"], fact_field)


def _check_method(m, key):
    if m not in METHODS:
        raise PtoError(f"«{key}»: неизвестный метод чтения «{m}» (допустимо: {', '.join(METHODS)})")


def _check_flags(flags, key):
    bad = [f for f in flags if f not in FLAGS]
    if bad:
        raise PtoError(f"«{key}»: неизвестные флаги {bad}")


def _agrees(fact_value_raw, value_type, quote):
    """Согласуется ли значение факта с цитатой доказательства (значение содержится в цитате)."""
    if not quote:
        return False
    if value_type in ("code", "standard", "enum", "number", "quantity", "date"):
        return norm_code(fact_value_raw) in norm_code(quote)
    return norm_text(fact_value_raw) in norm_text(quote)


def compute_F(store, value_raw, value_type, ev_ids, flags, fact_dv=None, fact_field=None):
    """-> (F, пояснение). Уровень по доказательствам, согласующимся со значением, и их происхождению.
    F2 — два независимых инструментальных запуска ОДНОГО места (документ, страница, зона и поле блока вывода:
    provenance.same_place), либо родной цифровой текст зарегистрированного запуска; каждое чтение должно указывать
    на поле факта (provenance.localizes). Чтения разных мест или разных подполей, повтор одного инструмента, чтение
    моделью — не F2."""
    evs = [store.get("evidence", i) for i in ev_ids]
    by_loc, notes, human = {}, [], False
    reads = []
    for e in evs:
        if e is None:
            continue
        if fact_dv is not None and e["docversion_id"] != fact_dv:
            notes.append(f"{e['key']}: доказательство другого документа или версии не учитывается")
            continue
        tb = store.get("text_block", e["text_block_id"]) if e["text_block_id"] else None
        tb_flags = set(json.loads(tb["flags_json"])) if tb else set()
        # LAYER_MISMATCH понижает и на уровне факта, и на уровне блока
        if e["method"] == "текстовый_слой" and "LAYER_MISMATCH" in (set(flags) | tb_flags):
            notes.append(f"{e['key']}: текстовый слой исключён (LAYER_MISMATCH)")
            continue
        if tb and (tb["zone"] or "") != (e["zone"] or ""):
            notes.append(f"{e['key']}: зона доказательства не совпадает с зоной текстового блока — не учитывается")
            continue
        if not evidence_field_ok(tb, fact_field, e):
            notes.append(f"{e['key']}: доказательство относится к полю «{(tb or e)['field_path']}», а не «{fact_field}»")
            continue
        if not _agrees(value_raw, value_type, e["quote_raw"]):
            notes.append(f"{e['key']}: цитата не содержит значения")
            continue
        kind, runs, why = P.evidence_reads(store, e, tb)
        if why:
            notes.append(why)
        if kind is None:
            continue
        loc = by_loc.setdefault((e["docversion_id"], e["page"], e["zone"]), set())
        if kind == "human":
            human = True
        elif kind == "reader":
            loc |= runs
            reads.append(P.read_of(store, e, tb, runs))
    if not by_loc:
        return 0, notes or ["нет доказательств"]
    if human:
        return 3, notes
    if P.reads_F2(store, reads, fact_field, value_raw, value_type):
        return 2, notes
    if any(len(runs) >= 2 for runs in by_loc.values()):
        notes.append("запуски одного места не независимы или относятся к разным полям (подполям) этого места, "
                     "либо чтение более широкого поля не указывает однозначно на поле факта")
    if len(by_loc) > 1:
        notes.append("чтения относятся к разным местам документа — не перепроверка одного места")
    return 1, notes + ["одно чтение"]


def fact_quote_ok(store, f):
    """Подтверждена ли цитата факта в месте: дословно в текстовом блоке / выводе читателя той же зоны и поля /
    сверена инженером, либо два независимых согласованных инструментальных чтения одного места. Доказательство
    с неподтверждённой привязкой не учитывается."""
    evs = [store.get("evidence", i) for i in json.loads(f["evidence_json"])]
    evs = [e for e in evs if e and e["docversion_id"] == f["docversion_id"]]
    reads = []
    for e in evs:
        tb = store.get("text_block", e["text_block_id"]) if e["text_block_id"] else None
        if tb and (tb["zone"] or "") != (e["zone"] or ""):
            continue
        if not evidence_field_ok(tb, f["field_path"], e):
            continue
        if not _agrees(f["value_raw"], f["value_type"], e["quote_raw"]):
            continue
        kind, runs, _ = P.evidence_reads(store, e, tb)
        if kind is None:
            continue
        if e["quote_verified"]:
            return True
        if kind == "reader":
            reads.append(P.read_of(store, e, tb, runs))
    return P.reads_F2(store, reads, f["field_path"], f["value_raw"], f["value_type"], native_ok=False)


def _check_ev_field(store, ev_id, fact_field, fact_key, ev_key):
    e = store.get("evidence", ev_id)
    tb = store.get("text_block", e["text_block_id"]) if e["text_block_id"] else None
    if not evidence_field_ok(tb, fact_field, e):
        raise PtoError(f"факт {fact_key}: доказательство «{ev_key}» относится к полю «{(tb or e)['field_path']}», "
                       f"а факт относится к полю «{fact_field}»")


def add_fact(store, f):
    for k in ("key", "doc", "subject", "attribute", "value_raw"):
        if f.get(k) in (None, ""):
            raise PtoError(f"факт {f.get('key')}: не задано поле {k}")
    if store.one("SELECT id FROM fact WHERE key=?", (f["key"],)):
        raise PtoError(f"факт «{f['key']}» уже загружен")
    dv = current_dv(store, f["doc"], f.get("vno"))
    info = dv_info(store, dv)
    vtype, per, work = attr_props(f["attribute"], f.get("value_type"))
    if vtype not in VALUE_TYPES:
        raise PtoError(f"факт {f['key']}: неизвестный тип значения {vtype}")
    flags = list(f.get("flags", []))
    _check_flags(flags, f["key"])
    link = int(f.get("link_level", 1))
    if link not in (1, 2):
        raise PtoError(f"факт {f['key']}: link_level должен быть 1 или 2")
    if link == 2 and f.get("link_basis") not in LINK_BASES:
        link = 1
        flags.append("L2_БЕЗ_ОСНОВАНИЯ_ПОНИЖЕНО")
    ev_ids = []
    for k in f.get("evidence", []):
        e = store.one("SELECT id, docversion_id FROM evidence WHERE key=?", (k,))
        if not e:
            raise PtoError(f"факт {f['key']}: доказательство «{k}» не найдено")
        if e["docversion_id"] != dv:
            raise PtoError(f"факт {f['key']}: доказательство «{k}» относится к другому документу или версии "
                           f"(доказательство подтверждает чтение только своего документа)")
        _check_ev_field(store, e["id"], f.get("field_path", ""), f["key"], k)
        ev_ids.append(e["id"])
    nv = normalize_value(vtype, f["value_raw"], f.get("unit_raw"), vocab_map(store), f["attribute"])
    F, notes = compute_F(store, f["value_raw"], vtype, ev_ids, flags, dv, f.get("field_path", ""))
    if f.get("F") is not None and int(f["F"]) < F:
        F = int(f["F"])
        notes.append("уровень понижен заявлением источника")
    basis_id = None
    if f.get("basis"):
        b = store.one("SELECT id FROM basis WHERE key=?", (f["basis"],))
        if not b:
            raise PtoError(f"факт {f['key']}: основание «{f['basis']}» не найдено")
        basis_id = b["id"]
    fid = store.next_id("fact", "FCT-")
    store.insert("fact", {
        "id": fid, "key": f["key"], "docversion_id": dv, "layer": f.get("layer") or info["layer"],
        "subject_id": subject_id(store, f["subject"]), "link_level": link, "link_basis": f.get("link_basis", ""),
        "attribute": f["attribute"], "value_type": vtype, "value_raw": str(f["value_raw"]),
        "value_norm": nv["value_norm"], "norm_method": nv["method"], "norm_error": nv["error"],
        "unit_raw": f.get("unit_raw", "") or "", "unit_norm": nv["unit_norm"], "qty_base": nv["qty_base"],
        "dim": nv["dim"], "work_type": f.get("work_type", "") or "", "scope": f.get("scope", "") or "",
        "period_from": f.get("period_from", "") or "", "period_to": f.get("period_to", "") or "",
        "field_path": f.get("field_path", ""), "F": F, "flags_json": _j(sorted(set(flags))),
        "evidence_json": _j(ev_ids), "basis_id": basis_id, "status": "действует"})
    store.insert("fact_level", {"id": store.next_id("fact_level", "FL-"), "fact_id": fid, "old_F": None, "new_F": F,
                                "reason": "; ".join(notes), "evidence_json": _j(ev_ids), "actor": "загрузка"})
    return fid


def attach_evidence(store, fact_key, ev_keys, actor="инженер", flags_add=()):
    """Добавить доказательства к факту (например, независимое повторное чтение) и пересчитать F."""
    f = store.one("SELECT * FROM fact WHERE key=?", (fact_key,))
    if not f:
        raise PtoError(f"факт «{fact_key}» не найден")
    ids = json.loads(f["evidence_json"])
    for k in ev_keys:
        e = store.one("SELECT id, docversion_id FROM evidence WHERE key=?", (k,))
        if not e:
            raise PtoError(f"доказательство «{k}» не найдено")
        if e["docversion_id"] != f["docversion_id"]:
            raise PtoError(f"факт {fact_key}: доказательство «{k}» относится к другому документу или версии")
        _check_ev_field(store, e["id"], f["field_path"], fact_key, k)
        if e["id"] not in ids:
            ids.append(e["id"])
    flags = sorted(set(json.loads(f["flags_json"])) | set(flags_add))
    _check_flags([x for x in flags if x != "L2_БЕЗ_ОСНОВАНИЯ_ПОНИЖЕНО"], fact_key)
    F, notes = compute_F(store, f["value_raw"], f["value_type"], ids, flags, f["docversion_id"], f["field_path"])
    store.update("fact", f["id"], {"evidence_json": _j(ids), "F": F, "flags_json": _j(flags)})
    store.insert("fact_level", {"id": store.next_id("fact_level", "FL-"), "fact_id": f["id"], "old_F": f["F"],
                                "new_F": F, "reason": "; ".join(notes) or "пересчёт", "evidence_json": _j(ids),
                                "actor": actor})
    return f["F"], F


def active_facts(store):
    """Факты текущих версий документов."""
    return store.q("SELECT f.*, d.lineage_key, d.id AS document_id FROM fact f "
                   "JOIN docversion dv ON dv.id=f.docversion_id JOIN document d ON d.id=dv.document_id "
                   "WHERE d.current_dv=f.docversion_id AND f.status='действует' ORDER BY f.id")
