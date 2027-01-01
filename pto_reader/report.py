"""Отчёты P1-MVP.2. Два слоя:
  * заключение для инженера и подрядчика — Word, Excel (лист «Замечания», 7 колонок), Markdown: сигналы ядра
    объединены по одной причине в пункты, у пункта только «что не так / где / что сделать / статус»
    (Подтверждено / Требует уточнения / Внутренний вопрос), исходные ID сохраняются;
  * техническое приложение — листы Excel «Сигналы системы», «Доказательства», «Проверено», «Чтение»,
    Техническое_приложение.md и Результат_проверки.json: файл, SHA-256, страница, зона, цитата, метод, уровень F,
    запуск читателя по каждому сигналу. Данные — из ядра (export.build + происхождение доказательств)."""
import json
from pathlib import Path
from pto_core.xdoc import RULE_TITLES

ROLE = {"a_no": "номер предыдущего акта", "a_date": "дата предыдущего акта", "b_no": "номер акта", "b_date": "дата акта",
        "date": "дата акта", "end": "окончание работ (п. 5)", "mat_no": "номер документа качества в АОСР",
        "qd_no": "номер документа качества", "mat_name": "материал в АОСР", "qd_product": "продукция в документе качества",
        "valid_to": "срок действия (по АОСР)", "start": "начало работ (п. 5)", "id_mark": "марка в ИД",
        "rd_mark": "марка по РД", "mark": "проектная марка", "est_qty": "объём в смете", "rd_qty": "длина по РД",
        "est_name": "позиция сметы", "aosr_code": "шифр в АОСР", "rd_code": "шифр РД", "ref": "ссылка в п. 4"}
KLASS = {"РАСХОЖДЕНИЕ": "Расхождение (подтверждено по документам)", "ВОПРОС": "Вопрос (требует проверки/сверки)",
         "НЕПРОВЕРЕНО": "Не проверено", "НАРУШЕНИЕ": "Нарушение", "РЕДАКЦИОННОЕ": "Редакционное"}


def _src(store, ev_id, role=""):
    e = store.get("evidence", ev_id)
    if not e:
        return None
    loc = store.one("SELECT l.page_from, s.rel_path, fv.sha256 FROM docloc l JOIN fversion fv ON fv.id=l.fversion_id "
                    "JOIN source s ON s.id=fv.source_id WHERE l.docversion_id=? ORDER BY l.id LIMIT 1", (e["docversion_id"],))
    doc = store.one("SELECT d.lineage_key FROM docversion dv JOIN document d ON d.id=dv.document_id WHERE dv.id=?",
                    (e["docversion_id"],))
    run = store.get("reader_run", e["reader_run_id"]) if e["reader_run_id"] else None
    return {"роль": role, "документ": doc["lineage_key"] if doc else "", "файл": loc["rel_path"] if loc else "",
            "sha256": loc["sha256"] if loc else "", "стр_файла": (loc["page_from"] + e["page"] - 1) if loc and e["page"] else None,
            "стр_документа": e["page"], "зона": e["zone"], "цитата": e["quote_raw"], "метод": e["method"],
            "инструмент": (run["tool_version"] if run and run["tool_version"].lower().startswith(run["tool"].lower())
                           else f"{run['tool']} {run['tool_version']}".strip()) if run else "", "запуск": e["reader_run_id"] or "",
            "источник": e["source"], "цитата_подтверждена": e["quote_verified"] or "",
            "отпечаток_привязки": e["binding_sha"]}


def issue_view(store, data):
    out = []
    for i in data["замечания"]:
        iss = store.get("issue", i["ID"])
        obs = store.get("observation", iss["last_obs"]) if iss["last_obs"] else None
        p = json.loads(obs["snapshot_json"])["proposal"] if obs else {}
        x = p.get("xdoc") or {}
        roles = {v: k for k, v in (x.get("roles") or {}).items()}
        sources = []
        for fid in json.loads(iss["fact_ids_json"] or "[]"):
            f = store.get("fact", fid)
            for eid in json.loads(f["evidence_json"]):
                s = _src(store, eid, ROLE.get(roles.get(fid, ""), roles.get(fid, "")))
                if s:
                    s.update({"роль_код": roles.get(fid, ""), "поле": f["field_path"], "значение": f["value_raw"], "F": f["F"],
                              "требует_сверки": "LOW_QUALITY" in json.loads(f["flags_json"] or "[]")})
                    sources.append(s)
        context = []
        for fid in p.get("context_facts", []):
            f = store.get("fact", fid)
            for eid in json.loads(f["evidence_json"]):
                s = _src(store, eid, "контекст")
                if s:
                    s.update({"роль_код": "контекст", "поле": f["field_path"], "значение": f["value_raw"], "F": f["F"],
                              "требует_сверки": "LOW_QUALITY" in json.loads(f["flags_json"] or "[]")})
                    context.append(s)
        # одна и та же цитата связанного документа (строка письма) приводится один раз
        seen, ctx1 = set(), []
        for c in context:
            k = (c["документ"], c["зона"].split(" | ")[0], c["цитата"]) if " | " not in c["зона"] else (c["документ"], c["зона"], c["цитата"])
            if k in seen:
                continue
            seen.add(k)
            ctx1.append(c)
        context = ctx1
        Fs = [s["F"] for s in sources]
        out.append({"ID": i["ID"], "класс": i["класс"], "статус": i["статус"], "раздел_02": i["раздел_02"],
                    "правило": i["правило"], "проверка": RULE_TITLES.get(i["правило"], i["правило"]),
                    "заголовок": i["заголовок"], "вопрос": i["вопрос"], "действие": i["исправление"],
                    "аудитория": i["аудитория"], "документы": i["якорь"].get("lineages", []),
                    "причины_класса": i["причины_класса"], "причины_недопуска": i["причины_недопуска"],
                    "связь": x.get("link", ""), "примечания": p.get("notes", []),
                    "подтверждение": {"F_мин": min(Fs) if Fs else None,
                                      "требуют_сверки": sorted({f"{s['документ']}, {s['поле']}" for s in sources if s["требует_сверки"]})},
                    "источники": sources, "контекст": context})
    order = {"РАСХОЖДЕНИЕ": 0, "НАРУШЕНИЕ": 0, "ВОПРОС": 1, "РЕДАКЦИОННОЕ": 2, "НЕПРОВЕРЕНО": 3}
    out.sort(key=lambda r: (order.get(r["класс"], 9), r["ID"]))
    return out




# =====================================================================================================================
# Представление для инженера и подрядчика (доработка P1-MVP.2): сигналы ядра объединяются по ОДНОЙ причине в пункты,
# у пункта — только «что не так / где / что сделать / статус». Технические доказательства — в приложении (Excel,
# Техническое_приложение.md, Результат_проверки.json). Классы ядра не меняются: представление их только читает.
# =====================================================================================================================
import re
from collections import OrderedDict

ST_CONFIRMED, ST_CLARIFY, ST_INTERNAL = "Подтверждено", "Требует уточнения", "Внутренний вопрос"
SECTIONS = ((ST_CONFIRMED, "Замечания подрядчику"), (ST_CLARIFY, "Вопросы для уточнения"),
            (ST_INTERNAL, "Внутренние вопросы инженера"))
STATUS_LINE = {ST_CONFIRMED: "Подтверждено по документам.", ST_CLARIFY: "Требует уточнения — не доказано.",
               ST_INTERNAL: "Внутренний вопрос — не замечание подрядчику."}
# сигнал, который сам по себе не становится подтверждённым замечанием (порядок номеров АОСР без основания)
NOT_SELF_CONFIRMING = ("XD_AOSR_ORDER",)
NO_OBJECT = "Название объекта не определено"
DOC_WORD = {"сертификат": "сертификате", "декларация": "декларации", "паспорт": "паспорте"}


def short(lineage):
    """«АОСР № 3 [Комплект_ИД_синт.pdf с.6–7]» → «АОСР № 3»; «ИС № 1 […]» → «исполнительная схема № 1»."""
    s = re.sub(r"\s*\[[^\]]*\](\s*\(\d+\))?\s*$", "", lineage or "").strip()
    s = re.sub(r"^ИС\b", "исполнительная схема", s)
    s = re.sub(r"^(Сертификат|Декларация|Письмо|Смета)\b", lambda m: m.group(1).lower(), s)
    return "проект (РД)" if s == "РД" else s


def plain(text):
    """Убрать из текста служебные места «[файл с.N]»."""
    return re.sub(r"\s*\[[^\]]*\.(?:pdf|docx|xlsx)[^\]]*\]", "", text or "").strip()


def _point(field):
    m = re.match(r"п(\d)", field or "")
    if m:
        return f"п. {m.group(1)}"
    m = re.match(r"позиция(\d+)", field or "")
    return f"позиция {m.group(1)}" if m else ""


def _rsrc(i, code):
    """Источник роли code; сначала доказательство уровня значения (зона «… | поле»)."""
    xs = [s for s in i["источники"] + i["контекст"] if s.get("роль_код") == code]
    xs.sort(key=lambda s: " | " not in s["зона"])
    return xs[0] if xs else None


def _v(i, code):
    s = _rsrc(i, code)
    return s["значение"] if s else ""


def _date(v):
    from pto_core.util import parse_date
    d = parse_date(v)[0] if v else None
    return f"{d:%d.%m.%Y}" if d else (v or "?")


def _pages(pg):
    if not pg:
        return ""
    if len(pg) == 1:
        return f"стр. {pg[0]}"
    if pg == list(range(pg[0], pg[-1] + 1)):
        return f"стр. {pg[0]}–{pg[-1]}"
    return "стр. " + ", ".join(map(str, pg))


def _where(sources):
    """«Комплект_ИД_синт.pdf: АОСР № 3 — стр. 6–7, п. 5; …» — по файлам, документам, страницам и пунктам."""
    files = OrderedDict()
    for s in sources:
        d = files.setdefault(Path(s["файл"]).name, OrderedDict()).setdefault(short(s["документ"]), {"стр": set(), "п": []})
        if s["стр_файла"] and not s["файл"].lower().endswith((".xlsx", ".docx")):  # у XLSX/DOCX страниц нет
            d["стр"].add(s["стр_файла"])
        pt = _point(s["поле"])
        if pt and pt not in d["п"]:
            d["п"].append(pt)
    return "; ".join(f"{f}: " + "; ".join(f"{doc} — " + ", ".join(t for t in (_pages(sorted(x["стр"])), *x["п"]) if t)
                                           for doc, x in docs.items()) for f, docs in files.items())


def _needs_check(issues):
    return any(s["требует_сверки"] for i in issues for s in i["источники"] + i["контекст"])


def _key_ocr(i):
    """Ключевое основание вывода (источники-роли, не связанные документы) прочитано только OCR и требует сверки."""
    return any(s["требует_сверки"] for s in i["источники"])


def _status(members):
    """Подтверждено — только если есть сигнал-расхождение, ключевые значения которого НЕ требуют сверки OCR.
    OCR связанного документа (письма) статус не понижает: он показывается отдельной оговоркой."""
    if all(i["аудитория"] == "внутреннее" for i in members):
        return ST_INTERNAL
    if any(i["класс"] in ("РАСХОЖДЕНИЕ", "НАРУШЕНИЕ") and i["правило"] not in NOT_SELF_CONFIRMING
           and not _key_ocr(i) for i in members):
        return ST_CONFIRMED
    return ST_CLARIFY


def _ocr_downgraded(members):
    return any(i["класс"] in ("РАСХОЖДЕНИЕ", "НАРУШЕНИЕ") and i["правило"] not in NOT_SELF_CONFIRMING
               for i in members) and _status(members) == ST_CLARIFY


# ---- тексты пунктов по причине ----

def _g_date(members):
    end = next((i for i in members if i["правило"] == "XD_AOSR_DATE_END"), None)
    order = next((i for i in members if i["правило"] == "XD_AOSR_ORDER"), None)
    act = short((_rsrc(end, "date") if end else _rsrc(order, "b_date"))["документ"])
    txt = []
    if end:
        txt.append(f"Акт датирован {_date(_v(end, 'date'))} — раньше окончания работ {_date(_v(end, 'end'))}, "
                   f"указанного в п. 5 этого же акта.")
    if order:
        a = short(_rsrc(order, "a_date")["документ"])
        txt.append(("Кроме того, акт" if end else "Акт") + f" датирован раньше {a} ({_date(_v(order, 'a_date'))}), "
                   f"хотя имеет больший номер.")
    todo = ("Сверить даты по общему журналу работ и фактическому освидетельствованию; исправить ошибочный реквизит "
            "(дату акта или даты п. 5).")
    if order:
        todo += " Несовпадение порядка номеров и дат актов само по себе не считать нарушением без основания."
    return {"тема": f"Дата {act}", "суть": " ".join(txt), "что_сделать": todo}


def _kind(rd):
    if "ЛСЭ" in (rd or "").upper():
        return "сигнальной ленты", "сигнальную ленту"
    if re.search(r"\d\s*[хx]\s*\d", rd or ""):
        return "кабеля", "кабель"
    return "материала", "материал"


def _g_mark(members, absorbed):
    mk = [i for i in members if i["правило"] == "XD_MARK_RD"]
    rd, idv = _v(mk[0], "rd_mark"), _v(mk[0], "id_mark")
    docs = []
    for i in mk:
        d = short(_rsrc(i, "id_mark")["документ"])
        if d not in docs:
            docs.append(d)
    kind, kind_acc = _kind(rd)
    txt = [f"В проекте указана {rd}, в документах ИД ({', '.join(docs)}) — {idv}."]
    # ВСЕ решения писем по этой замене (не первое найденное): одно на письмо
    decs = OrderedDict()
    for i in mk:
        for x in i["контекст"]:
            if x["поле"].endswith(".решение"):
                decs.setdefault((x["документ"], x["поле"]), x)
    decs = list(decs.values())
    ocr = any(x["требует_сверки"] for x in decs)
    conflict = len({_decision_cat(x["значение"]) for x in decs}) > 1
    if len(decs) == 1:
        dec = decs[0]
        txt.append(f"В письме о замене {'программа прочитала' if ocr else 'указано'} «{dec['значение']}»"
                   + (" — это прочитано со скана (OCR), нужна визуальная сверка." if ocr else "."))
    elif decs:
        lst = "; ".join(f"{short(x['документ'])} ({Path(x['файл']).name}) — «{x['значение']}»"
                        + (" [OCR]" if x["требует_сверки"] else "") for x in decs)
        txt.append(("Решения писем о замене противоречат друг другу: " if conflict else "Решения писем о замене: ")
                   + lst + "." + (" К какой работе относится каждое письмо, не установлено." if conflict else "")
                   + (" Прочитанное со скана (OCR) требует визуальной сверки." if ocr else ""))
    else:
        txt.append("Согласование замены в переданных письмах не найдено.")
    todo = ("Установить фактически применённую марку. " + ("Визуально подтвердить текст письма. " if ocr else "")
            + "Если замена была — оформить согласование и изменение проекта; документы ИД приводить в соответствие "
              f"с фактом, а не переписывать марку под проект. Если применена {rd} по проекту — исправить ИД.")
    related = []
    for c in absorbed:
        q = _rsrc(c, "qd_no")
        qd = short(q["документ"]) if q else "документ качества"
        related.append(f"{qd[:1].upper() + qd[1:]} на {kind_acc} охватывает фактически указанную марку {idv}. "
                       f"Отсутствие в нём проектной {rd} не является отдельным недостатком документа качества — "
                       f"вопрос рассматривается вместе с заменой (пункт «Марка {kind}»).")
    if conflict:
        todo = ("Установить, к какой работе относится каждое письмо, и какое решение действует; до этого замечание "
                "подрядчику не выдавать. " + todo)
    return {"тема": f"Марка {kind}", "суть": " ".join(txt), "что_сделать": todo, "связанное": related, "сверка": ocr,
            "конфликт": conflict}


def _g_qd_ref(i):
    no, name = _v(i, "mat_no"), _v(i, "mat_name")
    act = short(_rsrc(i, "mat_no")["документ"])
    q = _rsrc(i, "qd_no")
    if q:
        base = short(q["документ"]).split(" № ")[0]
        how = "на скане OCR прочитал" if q["требует_сверки"] else "указан"
        s = (f"В {act} для «{name}» указан документ качества № {no}; в {'приложенной' if base == 'декларация' else 'приложенном'} {DOC_WORD.get(base, 'документе')} "
             f"{how} № {q['значение']}.")
        todo = (f"Сверить номер по оригиналу документа качества. Если в {act} опечатка — исправить реквизит; если "
                f"приложен другой документ — предоставить документ № {no}.")
    else:
        s = f"В {act} для «{name}» указан документ качества № {no}; в переданном комплекте его нет."
        todo = f"Приложить документ качества № {no} или исправить ссылку в п. 3 {act}."
    return {"тема": f"Номер документа качества: {name}", "суть": s, "что_сделать": todo}


def _g_validity(i):
    act = short(_rsrc(i, "valid_to")["документ"])
    m = re.search(r"«([^»]+)»: срок действия документа № (.+?) — по", i["заголовок"])
    name, no = (m.group(1), m.group(2)) if m else ("материал", "")
    return {"тема": f"Срок документа качества: {name}",
            "суть": (f"В {act} срок документа качества {('№ ' + no + ' ') if no else ''}указан до "
                     f"{_date(_v(i, 'valid_to'))}, работы начаты {_date(_v(i, 'start'))}. Само по себе это не "
                     f"доказывает несоответствие материала: дата выпуска партии неизвестна."),
            "что_сделать": ("Проверить дату выпуска (поставки) партии и применимость документа по оригиналу; "
                            "только после этого решать, нужен ли другой документ качества.")}


def _g_estimate(i):
    est, rd = _rsrc(i, "est_qty"), _rsrc(i, "rd_qty")
    m = re.search(r"\|\s*([^|]+?)\s*\|\s*[\d.,]+\s*$", est["цитата"]) if est else None
    unit = m.group(1) if m else "м"
    isv = next((s["значение"] for s in i["контекст"] if s["поле"].endswith(".длина")), None)
    try:
        from decimal import Decimal
        diff = abs(Decimal(est["значение"].replace(",", ".")) - Decimal(rd["значение"].replace(",", ".")))
        dtxt = f" {diff.normalize():f} {unit}"
    except Exception:
        dtxt = ""
    return {"тема": "Объём: проект и смета",
            "суть": (f"«{_v(i, 'est_name')}»: проект — {rd['значение']} {unit}"
                     + (f", исполнительная схема — {isv} {unit}" if isv else "")
                     + f"; смета — {est['значение']} {unit}. Это расхождение исходных данных, а не доказательство "
                       f"объёма выполненных работ."),
            "что_сделать": (f"Уточнить основание разницы{dtxt} (запас, разделка, изменение трассы, ошибка). "
                            f"Выполненный объём подтверждать исполнительными данными и договорными правилами учёта.")}


def _g_generic(i):
    t = RULE_TITLES.get(i["правило"], "замечание")
    return {"тема": t[:1].upper() + t[1:], "суть": plain(i["заголовок"]),
            "что_сделать": plain(i["действие"]) or plain(i["вопрос"])}


def group_key(i):
    """Ключ причины: даты одного акта; одна и та же замена марки (проект → ИД). Остальное — отдельные пункты."""
    from pto_core.normalize import norm_code
    r = i["правило"]
    if r == "XD_AOSR_DATE_END" and _rsrc(i, "date"):
        return ("дата", _rsrc(i, "date")["документ"])
    if r == "XD_AOSR_ORDER" and _rsrc(i, "b_date"):
        return ("дата", _rsrc(i, "b_date")["документ"])
    if r == "XD_MARK_RD" and _rsrc(i, "rd_mark"):
        # одна причина = одно и то же требование ОДНОЙ РД (документ и графа) и одна и та же замена; совпадение
        # обозначений марок в разных проектах или разных графах РД — разные пункты
        rd = _rsrc(i, "rd_mark")
        # и одни и те же решения писем по замене: работы с разными решениями — разные пункты (RPT05)
        decs = tuple(sorted({_decision_cat(x["значение"]) for x in i["контекст"] if x["поле"].endswith(".решение")}))
        return ("марка", rd["документ"], rd["поле"], norm_code(rd["значение"]), norm_code(_v(i, "id_mark")), decs)
    return None


def _decision_cat(v):
    """Категория решения по точной формулировке: отказ («не согласовано»), условие, согласие."""
    t = (v or "").casefold()
    if re.search(r"(?<![а-яё])не\s+согласован", t):
        return "не согласовано"
    if re.search(r"услови", t):
        return "с условием"
    return "согласовано" if "согласован" in t else "не определено"


def _cover_belongs(c, members):
    """Вопрос об охвате проектной марки документом качества относится к пункту замены марки только при доказанной
    связи: та же графа той же РД; тот же применённый материал (документ, графа, значение); этот материал ссылается
    именно на этот документ качества (номер совпадает). Иначе вопрос остаётся самостоятельным пунктом."""
    from pto_core.normalize import norm_code
    cm, qd = _rsrc(c, "mark"), _rsrc(c, "qd_no")
    if not cm or not qd:
        return False
    rds = {(s["документ"], s["поле"]) for i in members for s in i["источники"] if s.get("роль_код") == "rd_mark"}
    ids = {(s["документ"], s["поле"], s["значение"]) for i in members for s in i["источники"] if s.get("роль_код") == "id_mark"}
    if (cm["документ"], cm["поле"]) not in rds:
        return False
    ctx = c["контекст"]
    mat = [x for x in ctx if (x["документ"], x["поле"], x["значение"]) in ids]
    for m in mat:
        base = m["поле"].rsplit(".", 1)[0]
        if any(x["документ"] == m["документ"] and x["поле"] == base + ".номер_документа"
               and norm_code(x["значение"]) == norm_code(qd["значение"]) for x in ctx):
            return True
    return False


def build_groups(issues):
    """Пункты заключения. Объединяется только одна причина; исходные ID сохраняются. Охват проектной марки документом
    качества при уже выявленной замене этой марки — не отдельное замечание, а «связанное» к пункту замены."""
    from pto_core.normalize import norm_code
    keyed = [(group_key(i), i) for i in issues]
    by = OrderedDict()
    for k, i in keyed:
        if k:
            by.setdefault(k, []).append(i)
    used, groups = set(), []
    for k, i in keyed:
        if i["ID"] in used:
            continue
        members = by[k] if k else [i]
        absorbed = []
        if k and k[0] == "марка":
            absorbed = [c for c in issues if c["правило"] == "XD_QD_COVER" and c["ID"] not in used
                        and _cover_belongs(c, members)]
        if i["правило"] == "XD_QD_COVER" and any(
                kk and kk[0] == "марка" and _cover_belongs(i, by[kk]) for kk in by):
            continue  # будет поглощён пунктом замены той же марки той же работы
        if k and k[0] == "дата":
            g = _g_date(members)
        elif k and k[0] == "марка":
            g = _g_mark(members, absorbed)
        else:
            g = {"XD_QD_REF": _g_qd_ref, "XD_QD_VALIDITY": _g_validity,
                 "XD_EST_RD_QTY": _g_estimate}.get(i["правило"], _g_generic)(i)
        used.update(x["ID"] for x in members + absorbed)
        st = _status(members)
        if g.pop("конфликт", False) and st == ST_CONFIRMED:
            st = ST_CLARIFY   # противоречивые решения писем — не подтверждённое замечание подрядчику
        if _ocr_downgraded(members):
            g["суть"] += (" Ключевое значение прочитано со скана (OCR) — расхождение не считается подтверждённым "
                          "до визуальной сверки.")
        srcs = [s for x in members for s in x["источники"]]
        ctx = [s for x in members for s in x["контекст"] if s["поле"].endswith((".решение", ".длина"))]
        need = g.pop("сверка", False) or _needs_check(members)
        g.update({"ID": [x["ID"] for x in members], "связанные_ID": [x["ID"] for x in absorbed], "статус": st,
                  "кому": {ST_CONFIRMED: "Подрядчику после сверки" if need else "Подрядчику",
                           ST_CLARIFY: "На уточнение", ST_INTERNAL: "Внутренний вопрос"}[st],
                  "где": _where(srcs + ctx), "связанное": g.get("связанное", [])})
        groups.append(g)
    rank = {ST_CONFIRMED: 0, ST_CLARIFY: 1, ST_INTERNAL: 2}
    groups.sort(key=lambda g: (rank[g["статус"]], min(g["ID"])))
    for n, g in enumerate(groups, 1):
        g["№"] = n
    return groups


def manual_checks(result):
    """Что не выполнено автоматически — коротко, с действием."""
    out = []
    for x in result["журнал_проверок"]:
        if x["итог"] != "не проверено":
            continue
        docs = [short(d) for d in x["документы"]]
        if x["проверка"] == "XD_QD_REF" and "отсутствие документа не утверждается" in x["пояснение"]:
            m = re.search(r"(п\. 3, материал \d+): документ № (.+?) по номеру не найден", x["пояснение"])
            out.append((f"{docs[0]}, {m.group(1) if m else 'п. 3'}: документ качества № {m.group(2) if m else '?'} "
                        f"не сопоставлен с документами комплекта — их номера на сканах прочитаны OCR неоднозначно или "
                        f"не прочитаны",
                        "Визуально сверить номер по оригиналу документа качества; не считать документ отсутствующим."))
        elif x["проверка"] == "XD_QD_REF" and len(docs) == 2:
            m = re.search(r"п\. 3, материал \d+", x["пояснение"])
            out.append((f"Номер {docs[1].split(' № ')[0]}и не подтверждён: на скане он прочитан OCR неоднозначно "
                        f"(ссылка в {docs[0]}{', ' + m.group(0) if m else ''})".replace("декларацияи", "декларации")
                        .replace("сертификати", "сертификата"),
                        "Визуально сверить номер по оригиналу; не считать документ отсутствующим."))
        else:
            t = plain(x["пояснение"])
            out.append((f"{'; '.join(docs)}: {t}" if docs else t[:1].upper() + t[1:],
                        "Сверить по оригиналу; не считать документ отсутствующим или ошибочным до сверки."))
    for p in result["чтение"]["проблемы"]:
        f = Path(p["файл"]).name
        if p["вид"] == "неподдерживаемый формат":
            out.append((f"Файл {f} не прочитан ({p['сообщение'].split(' — ')[0]})",
                        "Проверить вручную или приложить PDF; выводов по этому файлу нет."))
        elif p["вид"] == "реквизит не заполнен":
            out.append((f"{f}: {p['сообщение']}",
                        "Определить, требуется ли заполнение (по характеру работ, наличию последующих операций и "
                        "применимым требованиям); автоматическим нарушением не считается."))
        elif p["вид"] == "модель OCR":
            out.append(("Сканы распознаны стандартной моделью: качество распознавания ниже",
                        "Значения со сканов сверить с оригиналом; при возможности повторить проверку с моделью "
                        "повышенной точности."))
        elif p["вид"] == "вид документа не установлен":
            out.append((f"Не определён вид документа: {f}, стр. {p.get('страница', '')}",
                        "Определить вид документа вручную; в проверках он не участвовал."))
        else:
            out.append((f"{f}: {p['вид']} — {p['сообщение']}", "Проверить вручную недочитанную часть."))
    seen = set()
    for x in (result.get("рецензирование") or {}).get("не_размещено", []):
        k = (x["документ"], x["поле"])
        if k in seen:
            continue
        seen.add(k)
        who = f"пункт № {x['пункт']}" if x["пункт"] else "непроверенное место"
        out.append((f"Отметка ({who}) не поставлена в копии «{Path(x['файл']).name}», {short(x['документ'])}, "
                    f"значение «{x['значение']}»: {x['причина']}",
                    "Найти место вручную по заключению; ложная привязка не создавалась."))
    out.append(("Фактическое выполнение работ и полнота всего состава ИД этой проверкой не подтверждаются",
                "Сверить с ОЖР, фотофиксацией, приёмкой и утверждённым перечнем ИД."))
    return out


def ids_text(g, sep=", "):
    return sep.join(g["ID"] + [f"{x} (связанное)" for x in g["связанные_ID"]])


def review_lines(result):
    """Кратко о документах с замечаниями (для заключения): копии, отметки по статусам, что не отмечено."""
    rv = result.get("рецензирование")
    if not rv:
        return []
    pf = rv.get("по_файлам", {})
    parts = [f"{k.lower()} — {v}" for k, v in rv["по_статусам"].items()]
    out = [f"Папка «Документы с замечаниями» — полный комплект: {len(rv['файлы'])} файлов (с замечаниями — "
           f"{pf.get('С замечаниями', 0)}, без выявленных замечаний — {pf.get('Без выявленных замечаний', 0)}, "
           f"проверены частично — {pf.get('Проверен частично', 0)}, не проверены — {pf.get('Не проверен', 0)}); "
           f"отметок {rv['отметок']} "
           f"({', '.join(parts) if parts else 'нет'}). Цвет: красный — подтверждено, жёлтый — требует уточнения, "
           f"голубой — внутренний вопрос, серый — не проверено, зелёный — значение для сравнения (не ошибка). "
           f"«Без выявленных замечаний» не означает, что документ проверен полностью. Оригиналы не изменялись."]
    if not rv.get("готово", True):
        out.append("ВНИМАНИЕ: контроль полноты комплекта не пройден — " + "; ".join(rv.get("ошибки_полноты", [])))
    nn = len({(x["документ"], x["поле"]) for x in rv["не_размещено"]})
    if nn:
        out.append(f"Не отмечено в копиях (точное место не подтверждено): {nn} — см. «Что проверить вручную».")
    return out


def object_title(result):
    return (result.get("название_объекта") or {}).get("значение") or NO_OBJECT


ST_DONE, ST_PARTIAL, ST_NONE = "Проверка выполнена", "Проверка частично выполнена", "Проверка не выполнена"


def cover(result):
    """Покрытие проверки (P1-MVP.4). Для результатов без раздела «покрытие» — по журналу проверок."""
    c = result.get("покрытие")
    if c:
        return c
    pr = result.get("проверки", {})
    done = pr.get("проверок", 0) - pr.get("не_проверено", 0)
    why = [] if done else ["ни одна содержательная проверка не выполнена"]
    if pr.get("не_проверено"):
        why.append(f"не выполнено проверок: {pr['не_проверено']} из {pr.get('проверок', 0)}")
    return {"статус": ST_NONE if not done else (ST_PARTIAL if why else ST_DONE), "причины": why,
            "файлов": result["чтение"]["файлов"], "файлов_не_прочитано": 0, "документов": result["чтение"]["документов"],
            "документов_опознано": result["чтение"]["документов"], "документов_не_опознано": 0,
            "документов_не_обработано": 0, "проверок": pr.get("проверок", 0), "проверок_выполнено": done,
            "проверок_не_выполнено": pr.get("не_проверено", 0), "по_видам": {}, "по_файлам": {}}


def coverage_lines(result):
    """Состояние проверки: что прочитано, что действительно проверено и что осталось непроверенным."""
    c = cover(result)
    out = [f"Состояние проверки: {c['статус'].upper()}.",
           f"Прочитано файлов: {c['файлов'] - c['файлов_не_прочитано']} из {c['файлов']}; документов опознано: "
           f"{c['документов_опознано']} из {c['документов']} (не опознано — {c['документов_не_опознано']}, не обработано "
           f"— {c['документов_не_обработано']}); проверок выполнено: {c['проверок_выполнено']} из {c['проверок']}."]
    if c["статус"] != ST_DONE:
        out.append("Не проверено: " + "; ".join(c["причины"]) + ". Подробно — «Что проверить вручную».")
    part = [f"{k} — {v['выполнено']} из {v['выполнено'] + v['не_выполнено']}" for k, v in (c.get("по_видам") or {}).items()
            if v["не_выполнено"]]
    if part:
        out.append("Проверки, выполненные не полностью или не выполненные: " + "; ".join(part) + ".")
    oc = result.get("чтение", {}).get("OCR") or {}
    if oc.get("использовано"):
        out.append("Распознавание сканов (OCR): " + ("модель повышенной точности." if oc.get("модели") == "best" else
                   "стандартная модель — " + (oc.get("причина") or "выбрана явно") + "."))
    return out


def summary_lines(result, issues, groups):
    n = {st: sum(1 for g in groups if g["статус"] == st) for st, _ in SECTIONS}
    pr = result["проверки"]
    return coverage_lines(result) + [f"Проверено: {result['чтение']['файлов']} файлов, {result['чтение']['документов']} документов, "
            f"{pr['проверок']} проверок. Система выдала {len(issues)} сигналов; ниже они объединены по причине в "
            f"{len(groups)} пунктов: замечаний подрядчику — {n[ST_CONFIRMED]}, вопросов для уточнения — "
            f"{n[ST_CLARIFY]}, внутренних вопросов — {n[ST_INTERNAL]}. Не завершено автоматически (нужна ручная "
            f"проверка): {pr['не_проверено']}."]


def final_line(groups, result=None):
    """Итог. «Замечаний не выявлено» — только при выполненной проверке; при частичной — с оговоркой, что вывод
    относится только к выполненным проверкам; при невыполненной — вывод об отсутствии замечаний не делается."""
    c = cover(result) if result else {"статус": ST_DONE}
    t = {st: [g["тема"] for g in groups if g["статус"] == st] for st, _ in SECTIONS}
    parts = []
    if t[ST_CONFIRMED]:
        parts.append("Передать подрядчику после инженерной сверки: " + "; ".join(t[ST_CONFIRMED]))
    if t[ST_CLARIFY]:
        parts.append("Сначала уточнить: " + "; ".join(t[ST_CLARIFY]))
    if t[ST_INTERNAL]:
        parts.append("Рассмотреть внутри команды: " + "; ".join(t[ST_INTERNAL]))
    if c["статус"] == ST_NONE:
        return ("Итог. ПРОВЕРКА НЕ ВЫПОЛНЕНА: ни одна содержательная проверка не выполнена — вывод об отсутствии "
                "замечаний не делается. Проверить документы вручную (см. «Что проверить вручную»).")
    if c["статус"] == ST_PARTIAL:
        head = (f"Итог. ПРОВЕРКА ЧАСТИЧНО ВЫПОЛНЕНА (выполнено проверок: {c['проверок_выполнено']} из "
                f"{c['проверок']}). ")
        if not parts:
            return head + ("По выполненным проверкам замечаний не выявлено; это не вывод о качестве всего комплекта — "
                           "непроверенное перечислено в «Что проверить вручную».")
        return head + ". ".join(parts) + ". Непроверенное перечислено в «Что проверить вручную»."
    return "Итог. " + (". ".join(parts) if parts else "По выполненным проверкам замечаний не выявлено") + "."


# ---- Word ----

def write_docx(path, result, issues, groups):
    """Краткое заключение. Пункт (заголовок, статус, что не так, где, что сделать, ID) не разрывается между
    страницами: все его абзацы «не отрывать от следующего» и «не разрывать абзац»."""
    import docx
    from docx.shared import Pt, RGBColor, Cm
    d = docx.Document()
    for sec in d.sections:
        sec.top_margin = sec.bottom_margin = Cm(1.8)
        sec.left_margin, sec.right_margin = Cm(2.2), Cm(1.5)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Arial", Pt(10)
    st.paragraph_format.space_after, st.paragraph_format.space_before = Pt(2), Pt(0)
    st.paragraph_format.line_spacing = 1.05
    for name, size, before in (("Title", 16, 0), ("Subtitle", 11, 0), ("Heading 1", 12.5, 10), ("Heading 2", 11, 7)):
        hs = d.styles[name]
        hs.font.size = Pt(size)
        hs.paragraph_format.space_before, hs.paragraph_format.space_after = Pt(before), Pt(2)
        hs.paragraph_format.keep_with_next = True

    def para(text="", bold_label=None, size=None, grey=False, style=None, keep=False):
        p = d.add_paragraph(style=style) if style else d.add_paragraph()
        if bold_label:
            p.add_run(bold_label).bold = True
        r = p.add_run(text)
        if size:
            r.font.size = Pt(size)
        if grey:
            r.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
        p.paragraph_format.keep_together = True
        p.paragraph_format.keep_with_next = keep
        return p

    cp = d.core_properties   # нейтральные свойства документа (без названий программ и без имени человека)
    cp.author = cp.last_modified_by = "Рецензия ИД"
    cp.title, cp.comments, cp.subject, cp.keywords = "Заключение по исполнительной документации", "", "", ""
    d.add_paragraph("ЗАКЛЮЧЕНИЕ ПО ИСПОЛНИТЕЛЬНОЙ ДОКУМЕНТАЦИИ", style="Title")
    d.add_paragraph(object_title(result), style="Subtitle")
    para("Статус: предварительная автоматическая проверка. Решения принимает инженер ПТО.")
    for t in summary_lines(result, issues, groups) + review_lines(result):
        para(t)
    for stv, title in SECTIONS:
        gs = [g for g in groups if g["статус"] == stv]
        if not gs:
            continue
        d.add_heading(title, 1)
        for g in gs:
            d.add_heading(f"{g['№']}. {g['тема']}", 2)
            for lbl, val in (("Статус: ", STATUS_LINE[stv]), ("Что не так: ", g["суть"]), ("Где: ", g["где"]),
                             ("Что сделать: ", g["что_сделать"])):
                para(val, lbl, keep=True)
            para("Сигналы системы: " + ids_text(g), size=7.5, grey=True)
    rel = [t for g in groups for t in g["связанное"]]
    if rel:
        d.add_heading("Не выделено отдельным замечанием", 1)
        for t in rel:
            para(t)
    d.add_heading("Что проверить вручную", 1)
    for what, todo in manual_checks(result):
        para(f"{what}. {todo}", style="List Bullet")
    para(final_line(groups, result)).runs[0].bold = True
    para("Доказательства (цитаты, страницы, файлы) — во внутренних материалах проверки (техническое приложение).",
         size=7.5, grey=True)
    d.save(path)


# ---- Excel ----

MAIN_COLS = ["№", "Кому", "Суть вопроса", "Где проверить", "Что сделать", "Статус", "ID системы"]


def main_rows(groups):
    return [[g["№"], g["кому"], g["суть"], g["где"], g["что_сделать"], g["статус"],
             ids_text(g, "; ")] for g in groups]


def _neutral_app(path):
    """docProps/app.xml отчёта: нейтральное приложение вместо названия библиотеки записи."""
    import zipfile, re as _re
    tmp = Path(str(path) + ".tmp")
    with zipfile.ZipFile(path) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for info in zi.infolist():
            raw = zi.read(info.filename)
            if info.filename == "docProps/app.xml":
                raw = _re.sub(rb"<Application>[^<]*</Application>", "<Application>Microsoft Excel</Application>"
                              .encode(), raw)
            zo.writestr(info, raw)
    tmp.replace(path)


def _style_book(wb, widths):
    from openpyxl.styles import Alignment, Font, PatternFill
    for sh in wb.worksheets:
        for c in sh[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDE7F0")
        fixed = widths.get(sh.title, [])
        for k, col in enumerate(sh.columns):
            w = fixed[k] if k < len(fixed) else min(max(10, max((len(str(c.value or "")) for c in col), default=8) * 0.9), 60)
            sh.column_dimensions[col[0].column_letter].width = w
            for c in col:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        sh.freeze_panes = "A2"


def _save_book(wb, path, title):
    wb.properties.creator = wb.properties.lastModifiedBy = "Рецензия ИД"
    wb.properties.title = title
    wb.save(path)
    _neutral_app(path)


def write_xlsx(path, result, issues, groups):
    """Реестр для инженера и подрядчика: замечания, ручная проверка, состав комплекта — без технических
    обозначений. Технические листы — в write_tech_xlsx (отдельный файл)."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Замечания"
    ws.append(MAIN_COLS)
    for r in main_rows(groups):
        ws.append(r)
    mc = wb.create_sheet("Ручная проверка")
    mc.append(["№", "Не выполнено автоматически", "Что необходимо сделать"])
    for n, (w, t) in enumerate(manual_checks(result), 1):
        mc.append([n, w, t])
    rv = result.get("рецензирование")
    if rv:
        fl = wb.create_sheet("Комплект документов")
        fl.append(["Исходный файл", "Файл в папке «Документы с замечаниями»", "Статус", "Отметки в копии",
                   "Замечаний только в реестре", "Пояснение"])
        for f in rv["файлы"]:
            note = "; ".join(f["предупреждения"]) or ("неизменённая копия оригинала" if not f["рецензирован"] else
                                                      "копия с отметками, содержимое сверено с оригиналом")
            if f["статус"] == "Без выявленных замечаний":
                note = ("замечаний не выявлено, но документ не проверен полностью" +
                        ("; есть отметки «для сравнения»" if f["рецензирован"] else "") + ("; " + note if note else ""))
            elif f["статус"] in ("Проверен частично", "Не проверен") and f.get("почему_статус"):
                note = f["почему_статус"] + ("; " + note if note else "")
            fl.append([f["исходный"], f["копия_в_комплекте"], f["статус"],
                       f["отметок"] if f["рецензирован"] else "нет (неизменённая копия)", f["замечаний_в_реестре"], note])
        fl.append([])
        fl.append(["Контроль полноты комплекта", "пройден" if rv.get("готово") else "НЕ ПРОЙДЕН — комплект не готов",
                   f"файлов на входе {rv.get('опись', {}).get('входных_файлов')}, на выходе "
                   f"{rv.get('опись', {}).get('выходных_файлов')}", "", "", "; ".join(rv.get("ошибки_полноты", []))])
    c = cover(result)
    cv = wb.create_sheet("Покрытие проверки", 1)
    cv.append(["Показатель", "Значение"])
    for row in (("Состояние проверки", c["статус"]),
                ("Файлов прочитано", f"{c['файлов'] - c['файлов_не_прочитано']} из {c['файлов']}"),
                ("Документов опознано", f"{c['документов_опознано']} из {c['документов']}"),
                ("Документов не опознано", c["документов_не_опознано"]),
                ("Документов не обработано", c["документов_не_обработано"]),
                ("Проверок выполнено", f"{c['проверок_выполнено']} из {c['проверок']}"),
                ("Что не проверено", "; ".join(c["причины"]) or "—")):
        cv.append(list(row))
    if c.get("по_видам"):
        cv.append([])
        cv.append(["Вид проверки", "Выполнено / не выполнено"])
        for k, v in c["по_видам"].items():
            cv.append([k, f"{v['выполнено']} / {v['не_выполнено']}"])
    if c.get("по_файлам"):
        cv.append([])
        cv.append(["Файл", "Документов (опознано) / проверок выполнено / не выполнено"])
        for k, v in c["по_файлам"].items():
            cv.append([k, ("файл не прочитан" if v["не_прочитан"] else
                           f"{v['документов']} ({v['опознано']}) / {v['проверок_выполнено']} / {v['проверок_не_выполнено']}"
                           + (f"; не обработано документов: {v['не_обработано']}" if v["не_обработано"] else ""))])
    ab = wb.create_sheet("О формате")
    ab.append(["Показатель", "Комментарий"])
    for row in (("Объект", object_title(result)), ("Состояние проверки", c["статус"]),
                ("Пункты", f"{len(groups)} пунктов (сгруппированы по причине); ID в колонке «ID системы»"),
                ("Статусы", "Подтверждено — замечание подрядчику; Требует уточнения — не доказано; Внутренний вопрос — "
                            "не замечание подрядчику"),
                ("Цвета отметок в копиях", "красный — подтверждено; жёлтый — требует уточнения; голубой — внутренний "
                                           "вопрос; серый — не проверено; зелёный — значение для сравнения (не ошибка)"),
                ("Доказательства", "внутренние материалы: Техническое_приложение.xlsx, Техническое_приложение.md, "
                                   "Результат_проверки.json")):
        ab.append(list(row))
    _style_book(wb, {"Замечания": [5, 22, 60, 45, 60, 20, 26], "Ручная проверка": [5, 55, 70],
                     "Покрытие проверки": [48, 90],
                     "Комплект документов": [40, 50, 24, 18, 16, 70], "О формате": [24, 100]})
    _save_book(wb, path, "Реестр замечаний")


def write_tech_xlsx(path, result, issues, groups):
    """Внутреннее техническое приложение: сигналы ядра, доказательства (SHA-256, F, инструменты чтения), журнал
    проверок, чтение, отметки в документах и полная опись копий с SHA-256."""
    import openpyxl
    wb = openpyxl.Workbook()
    sg = wb.active
    sg.title = "Сигналы системы"
    sg.append(["ID", "Пункт №", "Класс ядра", "Правило", "Адресат", "Формулировка ядра", "Действие (ядро)",
               "Почему такой класс", "Связь значений", "Примечания"])
    gmap = {x: g["№"] for g in groups for x in g["ID"] + g["связанные_ID"]}
    for i in issues:
        sg.append([i["ID"], gmap.get(i["ID"]), i["класс"], i["правило"], i["аудитория"], i["заголовок"], i["действие"],
                   "; ".join(i["причины_класса"]), i["связь"], "; ".join(i["примечания"])])
    ev = wb.create_sheet("Доказательства")
    ev.append(["ID", "Роль", "Документ", "Файл", "SHA-256 файла", "Стр. файла", "Стр. документа", "Зона", "Поле",
               "Значение", "Цитата", "Метод", "Инструмент", "F", "Требует сверки", "Запуск читателя", "Источник",
               "Цитата подтверждена", "Отпечаток привязки"])
    for i in issues:
        for s in i["источники"] + i["контекст"]:
            ev.append([i["ID"], s["роль"], s["документ"], s["файл"], s["sha256"], s["стр_файла"], s["стр_документа"],
                       s["зона"], s["поле"], s["значение"], s["цитата"], s["метод"], s["инструмент"], s["F"],
                       "да" if s["требует_сверки"] else "нет", s["запуск"], s["источник"], s["цитата_подтверждена"],
                       s["отпечаток_привязки"]])
    ch = wb.create_sheet("Проверено")
    ch.append(["Проверка", "Код", "Документы", "Итог", "Пояснение"])
    for x in result["журнал_проверок"]:
        ch.append([x["что"], x["проверка"], "; ".join(x["документы"]), x["итог"], x["пояснение"]])
    rd = wb.create_sheet("Чтение")
    rd.append(["Файл", "Вид", "Страница", "Сообщение"])
    for pr in result["чтение"]["проблемы"]:
        rd.append([pr["файл"], pr["вид"], pr.get("страница", ""), pr["сообщение"]])
    rd.append(["Сверка текстового слоя с изображением",
               json.dumps(result["ядро"]["сверка_слоя_с_изображением"], ensure_ascii=False)])
    rd.append(["Уровни F фактов", json.dumps(result["ядро"]["уровни_F"], ensure_ascii=False)])
    rv = result.get("рецензирование")
    if rv:
        mk = wb.create_sheet("Отметки в документах")
        mk.append(["Пункт №", "ID", "Статус", "Роль значения", "Документ", "Поле", "Значение", "Файл", "Отмечено",
                   "Где отмечено", "Причина, если не отмечено"])
        for x in rv["отметки"]:
            mk.append([x["пункт"], x["ID"], x["статус"],
                       {"fix": "исправить/уточнить", "compare": "для сравнения (не ошибка)"}.get(x.get("вид"), ""),
                       x["документ"], x["поле"], x["значение"], x["файл"],
                       "да" if x.get("размещено") else "нет",
                       x.get("ячейка") or (f"PDF стр. {x.get('страница')} {x['рамка_pdf']}" if x.get("рамка_pdf") else ""),
                       x.get("причина") or ""])
        fl = wb.create_sheet("Опись копий")
        fl.append(["Исходный файл", "Файл в комплекте", "Статус", "Рецензирован", "Отметок", "Замечаний в реестре",
                   "SHA-256 оригинала", "SHA-256 копии", "Проверка копии", "Предупреждения"])
        for f in rv["файлы"]:
            fl.append([f["исходный"], f["копия_в_комплекте"], f["статус"], "да" if f["рецензирован"] else "нет",
                       f["отметок"], f["замечаний_в_реестре"], f["sha256_оригинала"], f.get("sha256_копии", ""),
                       f.get("проверка", "побайтная копия" if not f["рецензирован"] else ""),
                       "; ".join(f["предупреждения"])])
        fl.append([])
        fl.append(["Контроль полноты", "пройден" if rv.get("готово") else "НЕ пройден",
                   "; ".join(rv.get("ошибки_полноты", [])), json.dumps(rv.get("опись", {}), ensure_ascii=False)])
    _style_book(wb, {})
    _save_book(wb, path, "Техническое приложение")


# ---- Markdown: краткое заключение и техническое приложение ----

def write_md(path, result, issues, groups):
    L = ["# Заключение по исполнительной документации", "", f"**{object_title(result)}**", "",
         "Статус: предварительная автоматическая проверка. Решения принимает инженер ПТО.", ""]
    L += summary_lines(result, issues, groups) + review_lines(result) + [""]
    for stv, title in SECTIONS:
        gs = [g for g in groups if g["статус"] == stv]
        if not gs:
            continue
        L += [f"## {title}", ""]
        for g in gs:
            L += [f"### {g['№']}. {g['тема']}", "", f"**Статус:** {STATUS_LINE[stv]}", "",
                  f"**Что не так:** {g['суть']}", "", f"**Где:** {g['где']}", "",
                  f"**Что сделать:** {g['что_сделать']}", "",
                  f"<sub>Сигналы системы: {ids_text(g)}</sub>", ""]
    rel = [t for g in groups for t in g["связанное"]]
    if rel:
        L += ["## Не выделено отдельным замечанием", ""] + [f"- {t}" for t in rel] + [""]
    L += ["## Что проверить вручную", ""] + [f"- {w}. {t}" for w, t in manual_checks(result)]
    L += ["", f"**{final_line(groups, result)}**", "", "Доказательства (цитаты, страницы, файлы) — во внутренних материалах "
          "проверки (техническое приложение)."]
    Path(path).write_text("\n".join(L) + "\n", encoding="utf-8")


def _src_line(s):
    vis = "; ТРЕБУЕТ СВЕРКИ С ОРИГИНАЛОМ (OCR)" if s["требует_сверки"] else ""
    return (f"{s['документ']} — файл «{s['файл']}» (SHA-256 {s['sha256']}), стр. {s['стр_файла']}, зона "
            f"«{s['зона']}», поле {s['поле']}: «{s['цитата']}» [{s['метод']}, {s['инструмент']}, F{s['F']}{vis}; "
            f"запуск {s['запуск']}]")


def write_tech_md(path, result, issues, groups):
    gmap = {x: g["№"] for g in groups for x in g["ID"] + g["связанные_ID"]}
    L = [f"# Техническое приложение: {object_title(result)}", "",
         f"Claude ПТО 1.4, P1-MVP.2 (читатель {result['версия_читателя']}). Все сигналы системы с доказательствами. "
         f"Фактов: {result['ядро']['фактов']} (уровни: {result['ядро']['уровни_F']}).", ""]
    for i in issues:
        L += [f"## {i['ID']} (пункт заключения № {gmap.get(i['ID'])}) — {KLASS.get(i['класс'], i['класс'])}", "",
              f"**{i['заголовок']}**", "", f"- Проверка: {i['проверка']} (`{i['правило']}`); адресат: {i['аудитория']}"]
        if i["связь"]:
            L.append(f"- Связь значений: {i['связь']}")
        L.append("- Почему такой класс: " + "; ".join(i["причины_класса"]))
        L += ["- Источники:"] + [f"  - {_src_line(s)}" for s in i["источники"]]
        if i["контекст"]:
            L += ["- Связанные документы:"] + [f"  - {_src_line(s)}" for s in i["контекст"]]
        L += [f"- Действие (ядро): {i['действие']}", ""]
    L += ["## Журнал проверок", "", "| Проверка | Документы | Итог | Пояснение |", "|---|---|---|---|"]
    for x in result["журнал_проверок"]:
        L.append(f"| {x['что']} | {'; '.join(x['документы'])} | {x['итог']} | {x['пояснение'].replace('|', '/')} |")
    Path(path).write_text("\n".join(L) + "\n", encoding="utf-8")


def write_all(out, result, issues):
    out = Path(out)
    groups = result.get("пункты_заключения") or build_groups(issues)
    result["пункты_заключения"] = groups
    paths = {"word": out / "Заключение.docx", "excel": out / "Замечания.xlsx", "markdown": out / "Замечания.md",
             "приложение": out / "Техническое_приложение.md", "приложение_excel": out / "Техническое_приложение.xlsx"}
    write_md(paths["markdown"], result, issues, groups)
    write_tech_md(paths["приложение"], result, issues, groups)
    for k, fn in (("excel", write_xlsx), ("приложение_excel", write_tech_xlsx), ("word", write_docx)):
        try:
            fn(paths[k], result, issues, groups)
        except Exception as e:  # отчёт не обязателен для результата — сообщение вместо остановки
            paths.pop(k)
            result.setdefault("ошибки_отчётов", []).append(f"{k}: {e}")
    return paths
