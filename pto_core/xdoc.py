"""Междокументные проверки P1-MVP.2 (наружная КЛ 0,4 кВ): последовательность АОСР, ссылки на документы качества,
сроки их действия, марки по РД, покрытие марок документом качества, проект ↔ смета, ссылки на ИС и шифр проекта.

Проверки работают только по ФАКТАМ ядра (fact): значение дословно, уровень F по происхождению, доказательства с
цитатой. Связь значений разных документов устанавливается правилом и записывается с основанием; неустановленная
связь — вопрос, а не расхождение. Условие замечания ПЕРЕПРОВЕРЯЕТСЯ ядром (recheck) при оценке класса и при
проверке устранения: предложение не принимается на веру.

Классы (ворота gates.evaluate → gate): РАСХОЖДЕНИЕ — условие подтверждено ядром, все факты ≥ F2, цитаты
подтверждены в месте, связь установлена и правило допускает этот класс; иначе ВОПРОС с причиной. НАРУШЕНИЕ эти
проверки не выносят: нет нормативного основания B3 и полного реестра согласований — это решение инженера.
Ограничения по смыслу (задание P1-MVP.2):
  * проект ↔ смета (XD_EST_RD_QTY) — расхождение ИСХОДНЫХ данных, не доказательство нарушения объёмов работ;
  * срок действия документа качества до начала работ (XD_QD_VALIDITY) — всегда ВОПРОС: применимость документа к
    поставленной партии (дата выпуска) не установлена, материал несоответствующим не объявляется;
  * замена материала (XD_MARK_RD) — решение письма берётся по точной формулировке, включая отрицание
    «не согласовано»; согласование не отменяет различия с РД, отказ — не повышает класс до нарушения."""
import json, re
from itertools import combinations
from .normalize import norm_code, raw_spelling_diffs, char_name
from .util import parse_date
from .intake import new_run

RULES = ("XD_AOSR_ORDER", "XD_AOSR_DATE_END", "XD_QD_REF", "XD_QD_VALIDITY", "XD_MARK_RD", "XD_QD_COVER",
         "XD_EST_RD_QTY", "XD_PROJECT_CODE", "XD_IS_REF", "XD_WORK_MAT")
RULE_TITLES = {
    "XD_AOSR_ORDER": "последовательность номеров и дат АОСР",
    "XD_AOSR_DATE_END": "дата АОСР не раньше окончания работ (п. 5)",
    "XD_QD_REF": "документ качества, указанный в АОСР, есть в комплекте",
    "XD_QD_VALIDITY": "срок действия документа качества и период работ",
    "XD_MARK_RD": "марка материала в ИД соответствует РД (с учётом согласований)",
    "XD_QD_COVER": "марка охвачена документом качества",
    "XD_EST_RD_QTY": "объём проекта и сметы",
    "XD_PROJECT_CODE": "шифр проекта в п. 2 АОСР",
    "XD_IS_REF": "исполнительная схема, указанная в п. 4 АОСР, есть в комплекте",
    "XD_WORK_MAT": "материал в наименовании работ (п. 1) и применённый материал (п. 3) АОСР",
}
# высший класс, который правило может выдать
CEILING = {"XD_QD_VALIDITY": "ВОПРОС", "XD_QD_COVER": "ВОПРОС", "XD_IS_REF": "ВОПРОС", "XD_WORK_MAT": "ВОПРОС"}
CEILING_WHY = {
    "XD_QD_VALIDITY": "истечение срока действия документа качества до работ требует проверки применимости документа "
                      "к поставленной партии (дата выпуска); без этого материал несоответствующим не объявляется",
    "XD_QD_COVER": "охват марок документом качества влияет на приёмку только при применении этой марки — вопрос",
    "XD_IS_REF": "отсутствие схемы в переданной папке не доказывает её отсутствия у подрядчика (комплект может быть "
                 "неполным)",
    "XD_WORK_MAT": "различаются записи одного акта; какой материал применён фактически, по документам не установлено — "
                   "это вопрос инженеру, а не вывод о применении неправильного материала",
}
# Обозначения материала изделия (P1-MVP.4, К3): разные записи одного семейства считаются одним материалом
# (ПНД = ПЭ = полиэтилен); сравниваются только изделия одного вида (трубы) и только при обозначениях с обеих сторон.
MATERIAL_FAMILY = (("ПВХ", r"\bпвх\b|поливинилхлорид"), ("ПЭ", r"\bпнд\b|\bпэнд\b|\bпэ\b|полиэтилен"),
                   ("ПП", r"\bпп\b|полипропилен"), ("сталь", r"\bстал[ьи]\b|стальн"),
                   ("хризотилцемент", r"хризотилцемент|асбестоцемент|\bхц\b"))
PRODUCT = (("труба", r"\bтруб"),)


def material_family(text):
    t = (text or "").casefold().replace("ё", "е")
    return {fam for fam, rx in MATERIAL_FAMILY if re.search(rx, t)}


def product_of(text):
    t = (text or "").casefold().replace("ё", "е")
    return next((k for k, rx in PRODUCT if re.search(rx, t)), None)
KINDS = (("кабель", r"\bкабел[ьяи]"), ("лента", r"\bлент[аы]"), ("песок", r"\bпес[оо]?к|\bпеска\b"))


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def kind_of(text):
    t = (text or "").casefold().replace("ё", "е")
    for k, rx in KINDS:
        if re.search(rx, t):
            return k
    return None


def brand(mark):
    """Марка без сечения: «АВБбШв 4х120» → «АВБбШв»; «ЛСЭ-300» — целиком."""
    return (mark or "").split()[0] if mark else ""


def lev(a, b):
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _ops(a, b):
    import difflib
    return [o for o in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if o[0] != "equal"]


def ocr_only_diffs(a, b):
    """Различия нормализованных номеров a (надёжное чтение) и b (прочитан OCR). True — все различия похожи на
    искажение OCR: вставка/пропуск знака, неалфавитно-цифровые знаки («[», «|»), замена буквы (OCR путает Б/B, И/N,
    Л/J и т. п.). False — есть замена цифры на цифру той же длины (как «7»/«8» в номере): это может быть другой
    документ — нужен вопрос со сверкой."""
    ops = _ops(a, b)
    if not ops:
        return False
    return not any(t == "replace" and a[i1:i2].isdigit() and b[j1:j2].isdigit() and (i2 - i1) == (j2 - j1)
                   for t, i1, i2, j1, j2 in ops)


def diff_desc(a, b):
    """Описание различий двух нормализованных номеров: «7» → «8», пропуск «N», лишнее «[1»."""
    out = []
    for t, i1, i2, j1, j2 in _ops(a, b):
        if t == "replace":
            out.append(f"«{a[i1:i2]}» → «{b[j1:j2]}» (знак {i1 + 1})")
        elif t == "delete":
            out.append(f"нет «{a[i1:i2]}» (знак {i1 + 1})")
        else:
            out.append(f"лишнее «{b[j1:j2]}» (после знака {i1})")
    return "; ".join(out)


def _diff_pos(a, b):
    """Позиции различающихся символов нормализованных кодов одинаковой длины (для пояснения)."""
    if len(a) != len(b):
        return ""
    d = [f"«{x}»/«{y}» (позиция {i + 1})" for i, (x, y) in enumerate(zip(a, b)) if x != y]
    return ", ".join(d)


# ---- представление фактов ----

def view(store):
    """Документы текущих версий с их действующими фактами по полю: {lineage: {...}}."""
    docs = {}
    for d in store.q("SELECT d.*, dv.id AS dv FROM document d JOIN docversion dv ON dv.id=d.current_dv"):
        docs[d["lineage_key"]] = {"lineage": d["lineage_key"], "type": d["doc_type"], "layer": d["layer"],
                                  "title": d["title"], "dv": d["dv"], "f": {}}
    for f in store.q("SELECT f.*, d.lineage_key FROM fact f JOIN docversion dv ON dv.id=f.docversion_id "
                     "JOIN document d ON d.id=dv.document_id WHERE d.current_dv=f.docversion_id AND "
                     "f.status='действует' ORDER BY f.id"):
        docs[f["lineage_key"]]["f"][f["field_path"]] = f
    return docs


def _by_type(docs, *types):
    return [d for d in docs.values() if d["type"] in types]


def _date(f):
    return parse_date(f["value_raw"])[0] if f else None


def _qty(f):
    from decimal import Decimal
    return Decimal(f["qty_base"]) if f and f["qty_base"] not in (None, "") else None


def _flags(f):
    return set(json.loads(f["flags_json"] or "[]")) if f else set()


def _vis(f):
    return "LOW_QUALITY" in _flags(f)


def _desc(f):
    """Краткое описание факта для текста замечания: значение, документ, поле, уровень."""
    v = " (OCR, требует сверки с изображением)" if _vis(f) else ""
    return f"«{f['value_raw']}» ({f['lineage_key']}, {f['field_path']}, F{f['F']}{v})"


def materials(doc):
    """Материалы п. 3 АОСР: [{i, name, mark, no, from, to}] — по полям «п3.материалN.*»."""
    out = {}
    for fp, f in doc["f"].items():
        m = re.match(r"п3\.материал(\d+)\.(.+)$", fp)
        if m:
            out.setdefault(int(m.group(1)), {"i": int(m.group(1))})[m.group(2)] = f
    return [out[k] for k in sorted(out)]


def design(doc, what):
    """Кабели/ленты документа (РД, ИС): [{i, марка, длина}] по полям «кабельN.марка», «лентаN.марка»."""
    out = {}
    for fp, f in doc["f"].items():
        m = re.match(rf"{what}(\d+)\.(.+)$", fp)
        if m:
            out.setdefault(int(m.group(1)), {"i": int(m.group(1))})[m.group(2)] = f
    return [out[k] for k in sorted(out)]


def qd_marks(doc):
    return [f for fp, f in sorted(doc["f"].items()) if fp.startswith("марки.")]


def decisions(docs):
    """Решения писем-согласований: [{doc, решение, из, на, текст}] по полям «решениеN.*»."""
    out = []
    for d in _by_type(docs, "письмо"):
        items = {}
        for fp, f in d["f"].items():
            m = re.match(r"решение(\d+)\.(.+)$", fp)
            if m:
                items.setdefault(int(m.group(1)), {"doc": d})[m.group(2)] = f
        out += [items[k] for k in sorted(items)]
    return out


# ---- перепроверка условий (ядро) ----

def _fact(store, fid):
    """Факт с ключом документа (lineage_key)."""
    if not fid:
        return None
    return store.one("SELECT f.*, d.lineage_key FROM fact f JOIN docversion dv ON dv.id=f.docversion_id "
                     "JOIN document d ON d.id=dv.document_id WHERE f.id=?", (fid,))


def recheck(store, x):
    """Перепроверка условия замечания по текущим значениям фактов. -> (True | False | None, пояснение,
    связь_установлена, пояснение_связи). None — условие нельзя ни подтвердить, ни опровергнуть."""
    R = {k: _fact(store, v) for k, v in x.get("roles", {}).items()}
    if any(v is None for v in R.values()):
        return None, "факт замечания не найден", False, ""
    rule = x["rule"]
    link_ok, link_why = x.get("link_ok", True), x.get("link", "")
    if rule == "XD_AOSR_ORDER":
        da, db = _date(R["a_date"]), _date(R["b_date"])
        try:
            na, nb = int(R["a_no"]["value_raw"]), int(R["b_no"]["value_raw"])
        except ValueError:
            return None, "номера актов не числовые", link_ok, link_why
        if not (da and db):
            return None, "дата акта не распознана", link_ok, link_why
        return (nb > na and db < da), f"АОСР № {nb} от {db:%d.%m.%Y}, АОСР № {na} от {da:%d.%m.%Y}", link_ok, link_why
    if rule == "XD_AOSR_DATE_END":
        d, e = _date(R["date"]), _date(R["end"])
        if not (d and e):
            return None, "дата не распознана", link_ok, link_why
        return d < e, f"дата акта {d:%d.%m.%Y}, окончание работ {e:%d.%m.%Y}", link_ok, link_why
    if rule == "XD_QD_REF":
        no = norm_code(R["mat_no"]["value_raw"])
        others = [f for f in store.q("SELECT f.* FROM fact f JOIN docversion dv ON dv.id=f.docversion_id JOIN "
                                     "document d ON d.id=dv.document_id WHERE d.current_dv=f.docversion_id AND "
                                     "d.layer='документ_качества' AND f.field_path='номер' AND f.status='действует'")]
        exact = [f for f in others if norm_code(f["value_raw"]) == no]
        if exact:
            return False, "документ с этим номером есть в комплекте", link_ok, link_why
        if "qd_no" in R:
            return norm_code(R["qd_no"]["value_raw"]) != no, (f"в АОСР «{R['mat_no']['value_raw']}», в документе "
                                                             f"качества «{R['qd_no']['value_raw']}»"), link_ok, link_why
        return True, "документа с этим номером в комплекте нет", link_ok, link_why
    if rule == "XD_QD_VALIDITY":
        to, st = _date(R["valid_to"]), _date(R["start"])
        if not (to and st):
            return None, "дата не распознана", link_ok, link_why
        return to < st, f"срок действия по {to:%d.%m.%Y}, начало работ {st:%d.%m.%Y}", link_ok, link_why
    if rule == "XD_MARK_RD":
        if x.get("rd_count", 1) != 1 or "rd_mark" not in R:
            return None, "в РД несколько значений этого вида или несколько РД — связь не установлена", False, link_why
        a, b = norm_code(R["id_mark"]["value_raw"]), norm_code(R["rd_mark"]["value_raw"])
        return a != b, f"ИД «{R['id_mark']['value_raw']}», РД «{R['rd_mark']['value_raw']}»", link_ok, link_why
    if rule == "XD_QD_COVER":
        mk = R["mark"]["value_raw"]
        marks = [store.get("fact", i) for i in x.get("qd_marks", [])]
        cov = any(norm_code(m["value_raw"]) in (norm_code(mk), norm_code(brand(mk))) for m in marks if m)
        return (not cov), f"марка «{mk}», марки документа: {', '.join(m['value_raw'] for m in marks if m)}", link_ok, link_why
    if rule == "XD_EST_RD_QTY":
        a, b = _qty(R["est_qty"]), _qty(R["rd_qty"])
        if a is None or b is None or R["est_qty"]["dim"] != R["rd_qty"]["dim"]:
            return None, "количество не распознано или единицы несопоставимы", link_ok, link_why
        return a != b, f"смета {R['est_qty']['value_raw']} {R['est_qty']['unit_raw']}, РД {R['rd_qty']['value_raw']} " \
                       f"{R['rd_qty']['unit_raw']}", link_ok, link_why
    if rule == "XD_PROJECT_CODE":
        return (norm_code(R["aosr_code"]["value_raw"]) != norm_code(R["rd_code"]["value_raw"]),
                f"АОСР «{R['aosr_code']['value_raw']}», РД «{R['rd_code']['value_raw']}»", link_ok, link_why)
    if rule == "XD_WORK_MAT":
        a, b = material_family(R["work"]["value_raw"]), material_family(R["mat"]["value_raw"])
        if not (a and b):
            return None, "обозначение материала не найдено", link_ok, link_why
        return not (a & b), (f"п. 1 «{R['work']['value_raw']}» ({', '.join(sorted(a))}), п. 3 "
                             f"«{R['mat']['value_raw']}» ({', '.join(sorted(b))})"), link_ok, link_why
    if rule == "XD_IS_REF":
        no = norm_code(R["ref"]["value_raw"])
        hits = [f for f in store.q("SELECT f.value_raw FROM fact f JOIN docversion dv ON dv.id=f.docversion_id JOIN "
                                   "document d ON d.id=dv.document_id WHERE d.current_dv=f.docversion_id AND "
                                   "d.doc_type='исполнительная схема' AND f.field_path='номер' AND f.status='действует'")
                if norm_code(f["value_raw"]) == no]
        return (not hits), ("схема в комплекте есть" if hits else "схемы с этим номером в комплекте нет"), link_ok, link_why
    return None, f"правило {rule} не перепроверяется", False, ""


def gate(store, p):
    """Класс замечания междокументной проверки (решает ядро). -> (класс, [причины])."""
    from .facts import fact_quote_ok
    x = p.get("xdoc") or {}
    rule = x.get("rule", p.get("rule"))
    holds, detail, link_ok, link_why = recheck(store, x)
    if holds is False:
        return "ОТКЛОНЕНО", [f"условие не подтверждено повторной проверкой ядра: {detail}"]
    facts = [_fact(store, i) for i in p.get("facts", [])]
    facts = [f for f in facts if f]
    reasons = [f"повторная проверка ядра: {detail}"] if detail else []
    if holds is None:
        return "ВОПРОС", reasons + ["условие нельзя подтвердить по прочитанным значениям"] + list(p.get("notes", []))
    why = []
    if not facts:
        why.append("нет фактов")
    Fmin = min(f["F"] for f in facts) if facts else 0
    if Fmin == 0:
        return "НЕПРОВЕРЕНО", ["значение не подтверждено ни одним согласующимся доказательством (F0)"]
    if Fmin < 2:
        low = [f"{f['lineage_key']}, {f['field_path']}: F{f['F']}" + (" (OCR)" if _vis(f) else "")
               for f in facts if f["F"] < 2]
        why.append("значение прочитано одним методом (F1) — нужна сверка с оригиналом или второе независимое чтение: "
                   + "; ".join(low))
    bad_q = [f"{f['lineage_key']}, {f['field_path']}" for f in facts if not fact_quote_ok(store, f)]
    if bad_q:
        why.append("цитата не подтверждена в месте: " + "; ".join(bad_q))
    if not link_ok:
        why.append("связь значений не установлена" + (f": {link_why}" if link_why else ""))
    if CEILING.get(rule) == "ВОПРОС":
        return "ВОПРОС", reasons + [CEILING_WHY[rule]] + why + list(p.get("notes", []))
    if why:
        return "ВОПРОС", reasons + why + list(p.get("notes", []))
    return "РАСХОЖДЕНИЕ", reasons + ([f"связь: {link_why}"] if link_why else []) + list(p.get("notes", []))


def verify_issue(store, iss):
    """Устранение замечания (resolution.verify): по фактам текущих версий."""
    obs = store.get("observation", iss["last_obs"]) if iss["last_obs"] else None
    if not obs:
        return "НЕ_ДОКАЗАНО", "нет наблюдения"
    p = json.loads(obs["snapshot_json"])["proposal"]
    cur = {f["id"] for f in store.q("SELECT f.id FROM fact f JOIN docversion dv ON dv.id=f.docversion_id JOIN "
                                    "document d ON d.id=dv.document_id WHERE d.current_dv=f.docversion_id")}
    if any(fid not in cur for fid in p.get("facts", [])):
        return "НЕ_ДОКАЗАНО", "документ получил новую версию — нужна повторная междокументная проверка"
    holds, detail, _, _ = recheck(store, p.get("xdoc") or {})
    if holds is False and all(store.get("fact", i)["F"] >= 2 for i in p.get("facts", [])):
        return "УСТРАНЕНО", detail
    if holds:
        return "СОХРАНЯЕТСЯ", detail
    return "НЕ_ДОКАЗАНО", detail


# ---- проверки ----

class _Ctx:
    def __init__(self, store):
        self.store, self.docs = store, view(store)
        self.props, self.log, self.seen = [], [], set()

    def ok(self, rule, docs, text):
        self.log.append({"проверка": rule, "что": RULE_TITLES[rule], "документы": sorted(set(docs)),
                         "итог": "соответствует", "пояснение": text})

    def skip(self, rule, docs, text):
        self.log.append({"проверка": rule, "что": RULE_TITLES[rule], "документы": sorted(set(docs)),
                         "итог": "не проверено", "пояснение": text})

    def issue(self, rule, roles, lineages, title, fix, question="", audience="подрядчик", ctx="", notes=(),
              link="", link_ok=True, extra=None, context_facts=(), field=""):
        sig = (rule, tuple(sorted(set(lineages))), ctx)
        if sig in self.seen:
            return
        self.seen.add(sig)
        facts = [f for f in roles.values() if f]
        x = {"rule": rule, "roles": {k: f["id"] for k, f in roles.items() if f}, "link": link, "link_ok": link_ok,
             **(extra or {})}
        evid = sorted({e for f in list(facts) + list(context_facts) for e in json.loads(f["evidence_json"])})
        self.props.append({
            "rule": rule, "kind": "xdoc", "xdoc": x,
            "anchor": {"rule": rule, "lineages": sorted(set(lineages)), "field": field, "subject": "", "attribute": "",
                       "ctx": ctx},
            "facts": [f["id"] for f in facts], "evidence": evid, "text_blocks": [], "basis_id": None,
            "conclusion": "C-det", "priority": "техническое", "audience": audience, "title": title,
            "question": question, "fix_text": fix, "fix_values": [], "series_key": f"{rule}|{ctx}",
            "notes": list(notes), "context_facts": [f["id"] for f in context_facts],
            "docversions": sorted({f["docversion_id"] for f in list(facts) + list(context_facts)})})
        self.log.append({"проверка": rule, "что": RULE_TITLES[rule], "документы": sorted(set(lineages)),
                         "итог": "замечание", "пояснение": title})


def _num(f):
    try:
        return int(f["value_raw"])
    except (TypeError, ValueError):
        return None


def check_aosr(c):
    acts = []
    for d in _by_type(c.docs, "АОСР"):
        no, dt = d["f"].get("номер"), d["f"].get("дата")
        if not (no and dt and _num(no) is not None and _date(dt)):
            c.skip("XD_AOSR_ORDER", [d["lineage"]], "номер или дата акта не прочитаны")
            continue
        acts.append((_num(no), _date(dt), no, dt, d))
        end = d["f"].get("п5.окончание")
        if end and _date(end):
            if _date(dt) < _date(end):
                c.issue("XD_AOSR_DATE_END", {"date": dt, "end": end}, [d["lineage"]],
                        f"АОСР № {no['value_raw']} датирован {_date(dt):%d.%m.%Y} — раньше окончания работ "
                        f"{_date(end):%d.%m.%Y}, указанного в п. 5 этого же акта",
                        "Проверить по общему журналу работ фактические даты; освидетельствование оформляется после "
                        "выполнения работ — исправить дату акта или даты п. 5 по фактическим данным",
                        question="Когда фактически выполнены и освидетельствованы работы?", ctx="дата/п5",
                        link="одна графа документа (реквизиты одного акта)")
            else:
                c.ok("XD_AOSR_DATE_END", [d["lineage"]], f"дата акта {_date(dt):%d.%m.%Y} не раньше окончания работ "
                                                          f"{_date(end):%d.%m.%Y}")
        else:
            c.skip("XD_AOSR_DATE_END", [d["lineage"]], "даты п. 5 не прочитаны")
    acts.sort(key=lambda a: a[0])
    for (na, da, a_no, a_dt, A), (nb, db, b_no, b_dt, B) in zip(acts, acts[1:]):
        if db < da:
            c.issue("XD_AOSR_ORDER", {"a_no": a_no, "a_date": a_dt, "b_no": b_no, "b_date": b_dt},
                    [A["lineage"], B["lineage"]],
                    f"Нумерация и даты АОСР не согласованы: АОСР № {nb} от {db:%d.%m.%Y} датирован раньше "
                    f"АОСР № {na} от {da:%d.%m.%Y}",
                    "Сверить последовательность освидетельствования с общим журналом работ и технологией "
                    f"(п. 7 АОСР № {na}: последующие работы); исправить номер или дату акта",
                    question="Какой акт оформлен раньше и какие даты верны?", ctx=f"{na}->{nb}",
                    link="номера актов одного объекта (порядок нумерации)")
        else:
            c.ok("XD_AOSR_ORDER", [A["lineage"], B["lineage"]], f"№ {na} ({da:%d.%m.%Y}) → № {nb} ({db:%d.%m.%Y})")


def _qds(c):
    return _by_type(c.docs, "сертификат", "декларация", "паспорт")


def check_quality(c):
    qds = _qds(c)
    for d in _by_type(c.docs, "АОСР"):
        start = d["f"].get("п5.начало")
        for m in materials(d):
            no, name = m.get("номер_документа"), m.get("наименование")
            lbl = f"п. 3, материал {m['i']}"
            if not no:
                c.skip("XD_QD_REF", [d["lineage"]], f"{lbl}: номер документа качества не прочитан")
                continue
            exact = [q for q in qds if q["f"].get("номер") and norm_code(q["f"]["номер"]["value_raw"]) == norm_code(no["value_raw"])]
            linked = exact[0] if len(exact) == 1 else None
            if exact:
                q = exact[0]
                diffs = raw_spelling_diffs(no["value_raw"], q["f"]["номер"]["value_raw"])
                c.ok("XD_QD_REF", [d["lineage"], q["lineage"]], f"{lbl}: документ № {no['value_raw']} есть в комплекте"
                     + (f" (написание отличается: {', '.join(f'{char_name(a)}/{char_name(b)}' for _, a, b in diffs)}; "
                        f"номер по OCR требует сверки)" if diffs else ""))
            else:
                mk = kind_of(name["value_raw"]) if name else None
                cands = []
                for q in qds:
                    qn = q["f"].get("номер")
                    if not qn:
                        continue
                    a, b = norm_code(no["value_raw"]), norm_code(qn["value_raw"])
                    dist = lev(a, b)
                    pk = kind_of((q["f"].get("продукция") or {}).get("value_raw", ""))
                    lim = max(2, len(a) // 5) if _vis(qn) else 2   # номер, прочитанный OCR, искажается сильнее
                    if dist <= lim and (mk is None or pk is None or pk == mk):
                        cands.append((dist, q))
                cands.sort(key=lambda t: t[0])
                best = cands[0][1] if (len(cands) == 1 or (cands and cands[0][0] < cands[1][0])) else None
                if best is not None and _vis(best["f"]["номер"]) and \
                        ocr_only_diffs(norm_code(no["value_raw"]), norm_code(best["f"]["номер"]["value_raw"])):
                    # различия только в знаках, искажённых OCR: вероятно, тот же документ — не замечание, а сверка
                    linked = best
                    c.skip("XD_QD_REF", [d["lineage"], best["lineage"]],
                           f"{lbl}: в комплекте {best['type']} с номером, прочитанным OCR как «{best['f']['номер']['value_raw']}»; "
                           f"отличия от «{no['value_raw']}» — только знаки, искажённые OCR (вид продукции «{mk}»). "
                           f"Вероятно, тот же документ — сверить номер с оригиналом")
                elif best is not None:
                    q = cands[0][1]
                    qn, qp = q["f"]["номер"], q["f"].get("продукция")
                    pos = diff_desc(norm_code(no["value_raw"]), norm_code(qn["value_raw"]))
                    linked = q
                    c.issue("XD_QD_REF", {"mat_no": no, "qd_no": qn, "mat_name": name, **({"qd_product": qp} if qp else {})},
                            [d["lineage"], q["lineage"]],
                            f"{d['lineage']}, {lbl} «{name['value_raw'] if name else '?'}»: указан документ качества "
                            f"№ {no['value_raw']}, такого номера в комплекте нет; есть {q['type']} № {qn['value_raw']} "
                            f"({q['lineage']}) на «{qp['value_raw'] if qp else '?'}» — различие нормализованных номеров: {pos}",
                            "Сверить номер документа качества на оригинале. Если верен номер документа в комплекте — "
                            f"исправить п. 3 {d['lineage']}; если верен номер в акте — приложить документ № "
                            f"{no['value_raw']}",
                            question="Какой номер документа качества верен?", ctx=f"{lbl}",
                            link=f"вид продукции «{mk}» и близкий номер (различие {cands[0][0]} знак.)",
                            link_ok=True, field=f"п3.материал{m['i']}.номер_документа")
                else:
                    unread = [q for q in qds if (not q["f"].get("номер") or _vis(q["f"]["номер"])) and
                              (mk is None or kind_of((q["f"].get("продукция") or {}).get("value_raw", "")) in (None, mk))]
                    unknown = [x["lineage"] for x in _by_type(c.docs, "не_установлено", None, "")]
                    if unread or unknown:
                        # отсутствие не утверждается, пока в комплекте есть документ качества, номер которого не
                        # прочитан или прочитан только OCR, или документ неустановленного вида (P1-MVP.4)
                        c.skip("XD_QD_REF", [d["lineage"]] + [q["lineage"] for q in unread],
                               f"{lbl}: документ № {no['value_raw']} по номеру не найден, но в комплекте есть документы "
                               f"качества с номером, прочитанным OCR или не прочитанным ("
                               + ("; ".join(q["lineage"] for q in unread) or "—")
                               + (f"), и документы неустановленного вида ({'; '.join(unknown)}" if unknown else "")
                               + ") — сверить вручную; отсутствие документа не утверждается")
                    else:
                        c.issue("XD_QD_REF", {"mat_no": no, "mat_name": name}, [d["lineage"]],
                                f"{d['lineage']}, {lbl}: документ качества № {no['value_raw']} в комплекте не найден",
                                f"Приложить документ качества № {no['value_raw']} или исправить ссылку в п. 3",
                                question="Где документ качества, указанный в акте?", ctx=lbl, link_ok=True,
                                link="поиск по номеру среди документов качества комплекта",
                                field=f"п3.материал{m['i']}.номер_документа")
            # срок действия документа качества и период работ
            to = m.get("срок_по")
            if to and start and _date(to) and _date(start):
                qto = linked["f"].get("срок_по") if linked else None
                notes = ["Это не вывод о несоответствии материала: документ о соответствии распространяется на "
                         "продукцию, выпущенную (поставленную) в период его действия; дата выпуска партии не установлена"]
                if linked and not qto:
                    notes.append(f"срок действия в самом документе ({linked['lineage']}) не прочитан — требуется "
                                 f"визуальная сверка")
                elif qto and norm_code(qto["value_raw"]) != norm_code(to["value_raw"]):
                    notes.append(f"в документе качества срок «{qto['value_raw']}» отличается от указанного в акте")
                if _date(to) < _date(start):
                    c.issue("XD_QD_VALIDITY", {"valid_to": to, "start": start}, [d["lineage"]],
                            f"{d['lineage']}, {lbl} «{name['value_raw'] if name else '?'}»: срок действия документа "
                            f"№ {no['value_raw']} — по {_date(to):%d.%m.%Y}, работы начаты {_date(start):%d.%m.%Y}",
                            "Установить дату изготовления (поставки) партии по паспорту качества и товаросопроводительным "
                            "документам. Если партия выпущена в период действия документа — документ применим, указать "
                            "это в АОСР; если позже — представить действующий документ о соответствии",
                            question="Когда изготовлена (поставлена) партия материала?", ctx=lbl, notes=notes,
                            link="срок из п. 3 и даты из п. 5 одного акта",
                            context_facts=[x for x in (qto,) if x], field=f"п3.материал{m['i']}.срок_по")
                else:
                    c.ok("XD_QD_VALIDITY", [d["lineage"]], f"{lbl}: срок действия по {_date(to):%d.%m.%Y} не раньше "
                                                            f"начала работ {_date(start):%d.%m.%Y}")
            else:
                c.skip("XD_QD_VALIDITY", [d["lineage"]], f"{lbl}: срок документа или даты работ не прочитаны")


def _rd(c):
    return _by_type(c.docs, "РД")


def _decision_notes(c, kind, id_mark, rd_mark):
    """Решения писем по замене этого материала: точная формулировка, включая отрицание."""
    notes, ctxf = [], []
    for it in decisions(c.docs):
        frm, to = it.get("замена_из"), it.get("замена_на")
        dec, txt = it.get("решение"), it.get("текст")
        if not (frm and to and dec):
            continue
        if {norm_code(frm["value_raw"]), norm_code(to["value_raw"])} != {norm_code(id_mark), norm_code(rd_mark)}:
            continue
        num = it["doc"]["lineage"]
        neg = re.search(r"\bне\s+согласован", dec["value_raw"], re.I)
        vis = " (прочитано OCR — формулировку сверить с оригиналом)" if _vis(dec) or _vis(txt) else ""
        if neg:
            notes.append(f"замена «{frm['value_raw']}» на «{to['value_raw']}» НЕ согласована ({num}): "
                         f"«{(txt or dec)['value_raw']}»{vis}")
        else:
            notes.append(f"замена «{frm['value_raw']}» на «{to['value_raw']}» ({num}) — «{dec['value_raw']}»: "
                         f"«{(txt or dec)['value_raw']}»{vis}; различие с РД остаётся до внесения изменения в РД")
        ctxf += [x for x in (dec, txt, frm, to) if x]
    return notes, ctxf


def check_marks(c):
    rds = _rd(c)
    if not rds:
        c.skip("XD_MARK_RD", [], "РД в комплекте не опознана автоматически — марки с проектом не сравнивались")
        return
    rd_items = {"кабель": [], "лента": []}
    for r in rds:
        for it in design(r, "кабель"):
            if it.get("марка"):
                rd_items["кабель"].append(it["марка"])
        for it in design(r, "лента"):
            if it.get("марка"):
                rd_items["лента"].append(it["марка"])
    targets = []
    for d in _by_type(c.docs, "АОСР"):
        for m in materials(d):
            k = kind_of(m["наименование"]["value_raw"]) if m.get("наименование") else None
            if k in rd_items and m.get("марка"):
                targets.append((d, f"п. 3, материал {m['i']}", k, m["марка"], f"п3.материал{m['i']}.марка",
                                m.get("номер_документа")))
    for d in _by_type(c.docs, "исполнительная схема"):
        for what in ("кабель", "лента"):
            for it in design(d, what):
                if it.get("марка"):
                    targets.append((d, f"{what} {it['i']}", what, it["марка"], f"{what}{it['i']}.марка", None))
    rd_code = {r["lineage"]: r["f"].get("шифр") for r in rds}
    for d, lbl, k, mk, fp, docno in targets:
        rv = rd_items[k]
        # несколько РД (проектов): работа относится к той РД, шифр которой указан в п. 2 акта; без этой связи
        # совпадение обозначений марок в разных проектах не считается связью — вопрос, а не расхождение
        via = ""
        if len({f["lineage_key"] for f in rv}) > 1:
            code = d["f"].get("п2.шифр")
            sel = [f for f in rv if code and rd_code.get(f["lineage_key"])
                   and norm_code(rd_code[f["lineage_key"]]["value_raw"]) == norm_code(code["value_raw"])]
            if sel:
                rv, via = sel, f"; РД выбрана по шифру «{code['value_raw']}» из п. 2 акта"
        ambiguous = len({f["lineage_key"] for f in rv}) > 1
        distinct = {norm_code(f["value_raw"]): f for f in rv}
        if not rv:
            c.skip("XD_MARK_RD", [d["lineage"]], f"{lbl}: марку вида «{k}» в РД не удалось автоматически извлечь или "
                                                 f"однозначно сопоставить — сравнение с проектом не выполнено; "
                                                 f"отсутствие в проекте не утверждается")
            continue
        if len(distinct) > 1 or ambiguous:
            if norm_code(mk["value_raw"]) in distinct:
                c.ok("XD_MARK_RD", [d["lineage"]], f"{lbl}: «{mk['value_raw']}» совпадает с одним из значений РД")
            else:
                c.issue("XD_MARK_RD", {"id_mark": mk}, [d["lineage"]] + [f["lineage_key"] for f in rv],
                        f"{d['lineage']}, {lbl}: марка «{mk['value_raw']}» не совпадает ни с одним значением РД "
                        f"({', '.join(f['value_raw'] for f in distinct.values())}); к какому значению РД относится "
                        f"работа, не установлено", "Установить по РД, к какому участку относится работа, и сверить марку",
                        question="К какому значению РД относится работа?", ctx=lbl, link_ok=False,
                        link=("в комплекте несколько РД, проект работы по п. 2 не установлен" if ambiguous else
                              "в РД несколько значений этого вида"), extra={"rd_count": max(2, len(distinct))}, field=fp)
            continue
        rd = rv[0]
        if norm_code(mk["value_raw"]) == norm_code(rd["value_raw"]):
            c.ok("XD_MARK_RD", [d["lineage"], rd["lineage_key"]], f"{lbl}: «{mk['value_raw']}» = РД «{rd['value_raw']}»")
            continue
        notes, ctxf = _decision_notes(c, k, mk["value_raw"], rd["value_raw"])
        if not notes:
            notes.append("согласование замены в переданных письмах не найдено")
            unk = [x["lineage"] for x in _by_type(c.docs, "не_установлено", None, "")]
            if unk:
                notes.append("в комплекте есть документы неустановленного вида (" + "; ".join(unk) + ") — проверить "
                             "вручную, нет ли среди них согласования замены")
        c.issue("XD_MARK_RD", {"id_mark": mk, "rd_mark": rd}, [d["lineage"], rd["lineage_key"]],
                f"{d['lineage']}, {lbl}: марка «{mk['value_raw']}», по РД — «{rd['value_raw']}» ({rd['lineage_key']})",
                f"Применить материал по РД («{rd['value_raw']}») либо оформить согласование замены с проектировщиком и "
                f"заказчиком и изменение РД; после этого привести {d['lineage']} в соответствие с фактически "
                f"применённым материалом",
                question="Согласована ли замена и внесена ли она в РД?", ctx=lbl, notes=notes,
                link=f"единственное значение вида «{k}» в РД{via}", extra={"rd_count": 1}, context_facts=ctxf,
                field=fp)
        # Д6: проектная марка и документ качества, представленный на этот материал
        for q in _qds(c):
            qm = qd_marks(q)
            if not qm or kind_of((q["f"].get("продукция") or {}).get("value_raw", "")) != k:
                continue
            covered_id = any(norm_code(x["value_raw"]) in (norm_code(mk["value_raw"]), norm_code(brand(mk["value_raw"])))
                             for x in qm)
            covered_rd = any(norm_code(x["value_raw"]) in (norm_code(rd["value_raw"]), norm_code(brand(rd["value_raw"])))
                             for x in qm)
            if covered_id and not covered_rd:
                ocr = any(_vis(x) for x in qm)
                if ocr:
                    c.skip("XD_QD_COVER", [q["lineage"]], f"марки документа прочитаны OCR — охват марки «{rd['value_raw']}» "
                                                         f"не проверяется без сверки")
                    continue
                c.issue("XD_QD_COVER", {"mark": rd, "qd_no": q["f"].get("номер")}, [q["lineage"], rd["lineage_key"]],
                        f"{q['lineage']} распространяется на марки {', '.join(x['value_raw'] for x in qm)} — проектная "
                        f"марка «{rd['value_raw']}» им не охвачена (документ представлен на фактически применённую "
                        f"«{mk['value_raw']}»)",
                        f"При применении «{rd['value_raw']}» по РД потребуется документ о соответствии, распространяющийся "
                        f"на эту марку", question=f"Каким документом качества будет подтверждена «{rd['value_raw']}»?",
                        ctx=f"{q['lineage']}|{rd['value_raw']}", link=f"вид продукции «{k}» документа качества",
                        extra={"qd_marks": [x["id"] for x in qm]}, field="марки",
                        # контекст для представления: применённый материал и его ссылка на ЭТОТ документ качества
                        # (только при точном совпадении номера) — доказанная связь «материал ↔ документ качества»
                        context_facts=[mk] + ([docno] if docno and q["f"].get("номер") and norm_code(
                            docno["value_raw"]) == norm_code(q["f"]["номер"]["value_raw"]) else []))


def check_estimate(c):
    rds, ests = _rd(c), _by_type(c.docs, "смета")
    if not ests:
        c.skip("XD_EST_RD_QTY", [], "смета в комплекте не найдена")
        return
    rd_cables = [it for r in rds for it in design(r, "кабель") if it.get("марка")]
    is_cables = [it for d in _by_type(c.docs, "исполнительная схема") for it in design(d, "кабель") if it.get("длина")]
    for e in ests:
        pos = {}
        for fp, f in e["f"].items():
            m = re.match(r"позиция(\d+)\.(.+)$", fp)
            if m:
                pos.setdefault(int(m.group(1)), {})[m.group(2)] = f
        for n0 in sorted(pos):
            p = pos[n0]
            n = p["номер"]["value_raw"] if p.get("номер") else n0     # номер позиции по смете
            name, qty = p.get("наименование"), p.get("количество")
            if not (name and qty):
                continue
            k = kind_of(name["value_raw"])
            if k != "кабель" or not re.search(r"прокладк", name["value_raw"], re.I):
                if k == "лента":
                    c.skip("XD_EST_RD_QTY", [e["lineage"]], f"позиция {n} «{name['value_raw']}»: длину ленты в РД не удалось автоматически извлечь — "
                                                           f"объём не сравнивался")
                continue
            hits = [it for it in rd_cables if norm_code(it["марка"]["value_raw"]) in norm_code(name["value_raw"])]
            if len(hits) != 1 or not hits[0].get("длина"):
                c.skip("XD_EST_RD_QTY", [e["lineage"]], f"позиция {n}: кабель позиции не удалось однозначно сопоставить с "
                                                       f"извлечёнными из РД значениями — объём не сравнивался "
                                                       f"({len(hits)} совпадений по марке)")
                continue
            rdl = hits[0]["длина"]
            if _qty(qty) is None or _qty(rdl) is None or qty["dim"] != rdl["dim"]:
                c.skip("XD_EST_RD_QTY", [e["lineage"]], f"позиция {n}: единицы несопоставимы")
                continue
            if _qty(qty) == _qty(rdl):
                c.ok("XD_EST_RD_QTY", [e["lineage"], rdl["lineage_key"]], f"позиция {n}: {qty['value_raw']} = РД")
                continue
            notes = ["расхождение исходных данных (проект ↔ смета); это НЕ доказательство нарушения объёмов выполненных "
                     "работ — фактический объём подтверждается исполнительной документацией (ИС, ОЖР), а не сметой"]
            same = [it for it in is_cables if norm_code(it["марка"]["value_raw"]) == norm_code(hits[0]["марка"]["value_raw"])]
            for it in same:
                notes.append(f"исполнительная схема ({it['длина']['lineage_key']}): {it['длина']['value_raw']} "
                             f"{it['длина']['unit_raw']}")
            c.issue("XD_EST_RD_QTY", {"est_qty": qty, "rd_qty": rdl, "est_name": name}, [e["lineage"], rdl["lineage_key"]],
                    f"Объём «{name['value_raw']}»: в смете {qty['value_raw']} {qty['unit_raw']}, в РД "
                    f"{rdl['value_raw']} {rdl['unit_raw']} ({rdl['lineage_key']})",
                    "Уточнить у сметчика и заказчика основание объёма сметы (запас на разделку, изменение трассы, "
                    "ошибка); объём к оплате подтверждать по исполнительной документации, а не по смете",
                    question="Какой объём является исходным для расчёта и чем обоснована разница?",
                    audience="внутреннее", ctx=f"позиция {n}", notes=notes,
                    link="марка кабеля в наименовании позиции = единственный кабель этой марки в РД",
                    context_facts=[it["длина"] for it in same], field=f"позиция{n0}.количество")


def check_refs(c):
    rd_codes = [r["f"]["шифр"] for r in _rd(c) if r["f"].get("шифр")]
    for d in _by_type(c.docs, "АОСР"):
        code = d["f"].get("п2.шифр")
        if code and len({norm_code(x["value_raw"]) for x in rd_codes}) == 1:
            rd = rd_codes[0]
            if norm_code(code["value_raw"]) == norm_code(rd["value_raw"]):
                c.ok("XD_PROJECT_CODE", [d["lineage"], rd["lineage_key"]], f"шифр «{code['value_raw']}» = РД")
            else:
                c.issue("XD_PROJECT_CODE", {"aosr_code": code, "rd_code": rd}, [d["lineage"], rd["lineage_key"]],
                        f"{d['lineage']}: шифр проекта в п. 2 «{code['value_raw']}», в РД «{rd['value_raw']}»",
                        "Указать в п. 2 шифр рабочей документации, по которой выполнены работы", ctx="п2",
                        link="единственная РД в комплекте", field="п2.шифр")
        else:
            c.skip("XD_PROJECT_CODE", [d["lineage"]], "шифр в п. 2 или РД не прочитаны однозначно")
        for fp, ref in sorted(d["f"].items()):
            if fp.startswith("п4.ИС"):
                ok = [s for s in _by_type(c.docs, "исполнительная схема")
                      if s["f"].get("номер") and norm_code(s["f"]["номер"]["value_raw"]) == norm_code(ref["value_raw"])]
                if ok:
                    c.ok("XD_IS_REF", [d["lineage"], ok[0]["lineage"]], f"ИС № {ref['value_raw']} есть в комплекте")
                else:
                    c.issue("XD_IS_REF", {"ref": ref}, [d["lineage"]],
                            f"{d['lineage']}: исполнительная схема № {ref['value_raw']}, указанная в п. 4, в комплекте "
                            f"не найдена", f"Приложить ИС № {ref['value_raw']} к акту", ctx=fp,
                            question="Где исполнительная схема, указанная в акте?", field=fp)


def check_work_material(c):
    """К3 (P1-MVP.4): материал изделия в наименовании работ п. 1 и применённый материал того же вида в п. 3 одного
    АОСР («прокладка ПВХ труб» — «труба ПНД»). Только ВОПРОС: какой материал применён, по документам не установлено."""
    for d in _by_type(c.docs, "АОСР"):
        work = d["f"].get("п1.работы")
        if not work:
            continue
        prod = product_of(work["value_raw"])
        fam_w = material_family(work["value_raw"])
        if not (prod and fam_w):
            continue
        # правило применимо, только если в п. 3 есть изделия того же вида с обозначением материала; иначе оно не
        # применяется (не «не проверено»: сравнивать нечего)
        mats = [m for m in materials(d) if m.get("наименование") and product_of(m["наименование"]["value_raw"]) == prod
                and material_family(m["наименование"]["value_raw"])]
        for m in mats:
            fam_m = material_family(m["наименование"]["value_raw"])
            lbl = f"п. 3, материал {m['i']}"
            if fam_m & fam_w:
                c.ok("XD_WORK_MAT", [d["lineage"]], f"п. 1 и {lbl}: {', '.join(sorted(fam_w & fam_m))}")
            else:
                c.issue("XD_WORK_MAT", {"work": work, "mat": m["наименование"]}, [d["lineage"]],
                        f"{d['lineage']}: в наименовании работ (п. 1) — «{work['value_raw']}» "
                        f"({', '.join(sorted(fam_w))}), а в применённых материалах ({lbl}) — "
                        f"«{m['наименование']['value_raw']}» ({', '.join(sorted(fam_m))})",
                        "Уточнить, из какого материала изделия применены фактически (по документу качества и "
                        "поставке), и привести наименование работ в п. 1 и п. 3 акта к одному обозначению",
                        question="Из какого материала фактически применены изделия?", ctx=lbl,
                        notes=["это вопрос о несовпадении записей одного акта, а не вывод о применении неправильного "
                               "материала"],
                        link="наименование работ и применённый материал одного акта (вид изделия «" + prod + "»)",
                        field=f"п3.материал{m['i']}.наименование")


CHECKS = (check_aosr, check_quality, check_marks, check_estimate, check_refs, check_work_material)


def run(store, actor="система"):
    """Междокументные проверки. -> (run_id, предложения, сводка с журналом «проверено / не проверено»)."""
    c = _Ctx(store)
    for fn in CHECKS:
        fn(c)
    from .crosscheck import scope_for
    summ = {"предложений": len(c.props), "проверок": len(c.log),
            "соответствует": sum(1 for x in c.log if x["итог"] == "соответствует"),
            "замечание": sum(1 for x in c.log if x["итог"] == "замечание"),
            "не_проверено": sum(1 for x in c.log if x["итог"] == "не проверено")}
    with store.tx("xdoc", actor):
        # журнал «проверено / не проверено / почему» хранится в параметрах прогона (result_json перезаписывает
        # findings.process своей сводкой)
        rid = new_run(store, "xdoc", actor, {"правила": list(RULES), "сводка": summ, "журнал_проверок": c.log},
                      scope_for(store, RULES))
    return rid, c.props, {**summ, "журнал": c.log}
