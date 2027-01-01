"""Нормативная база (P0.2.2): реестр нормативных документов, пунктов и их редакций; источник и дословная цитата
пункта; интервалы действия; применимость; вычисляемый уровень основания B0–B3; нормативные неопределённости.

Принципы:
  * Текст пункта не выдумывается. Цитата принимается только из зарегистрированного источника (файл, копируемый в
    папку проверки, SHA-256, страницы) и только если дословно (с точностью до пробелов и переносов строк) есть на
    указанной странице. Источник «вторичный» цитату не подтверждает (основание остаётся непроверенным).
  * Редакции задаются по каждому пункту. Изменяющий документ (amends) перечисляет изменяемые пункты; редакция
    «в изменении X» допустима только для перечисленных пунктов и только с даты вступления X; для перечисленного
    пункта такая редакция обязательна. Изменение НЕ распространяется на другие пункты автоматически.
  * Полнота (P0.2.2n, Н01): текст редакции — «подтверждена», только если это ПОЛНЫЙ пункт: начинается с номера
    пункта и заканчивается перед следующим пунктом того же или высшего уровня (подпункты и оговорки внутри) или в
    кавычках изменяющего текста; иначе «фрагмент» (точность цитаты подтверждена, полнота требования — нет: B1).
  * Идентичность (Н02): источник цитаты должен относиться к этому документу (doc источника или источник
    реквизитов документа; для редакции «в изменении X» — документ X) и к этой редакции (edition источника:
    исходная | изменение:<документ> | на:<дата>); B3 — только при сверенных реквизитах.
  * Обязательность (Н02): B3 требует основания обязательности конкретного положения: сам_документ (документ
    обязательный), норма_отсылка (пункт обязательного документа не ниже B2), договор или проект (реквизит
    документа объекта). ГОСТ/СП по умолчанию «добровольный» — B3 только через отсылку, договор или проект.
  * Уровень вычисляется, заявленный — не принимается:
      B0 — основания нет;
      B1 — известен документ (реквизиты), но текст пункта действующей на даты редакции не подтверждён источником,
           редакция не установлена/неоднозначна, документ не действует на дату или дат нет;
      B2 — текст пункта редакции, действующей на все даты, дословно подтверждён официальным/проверенным источником;
      B3 — B2 и применимость этой редакции к области основания подтверждена участником с действующей ролью
           инженера (условие и обоснование записаны); для рекомендательного документа B3 недоступен.
  * Неопределённости (реквизиты не сверены, текста нет, редакция не установлена и др.) записываются в журнал.
Сеть не используется: источники — только файлы, предоставленные пользователем."""
import json, re, shutil
from pathlib import Path
from .util import PtoError, canon, sha256_file, sha256_text, parse_date, today
from .roles import require, role_of

FORMAT = "pto-norm-registry/1"
SOURCE_KINDS = ("официальный", "проверенный", "вторичный")
VERIFYING = ("официальный", "проверенный")
REQ_STATUS = ("сверены_с_источником", "по_вторичному_источнику", "не_сверены")
FORCE = ("обязательный", "добровольный", "рекомендательный", "не_установлено")
OBLIGATION = ("сам_документ", "норма_отсылка", "договор", "проект")
UNC_KINDS = ("реквизиты_не_сверены", "реквизиты_по_вторичному_источнику", "текст_отсутствует", "текст_не_проверен",
             "вторичный_источник", "редакция_не_установлена", "иное")


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)


def norm_ws(s):
    return " ".join((s or "").replace("­", "").replace(" ", " ").split())


def _date(v, what):
    if v in (None, ""):
        return ""
    d, err = parse_date(v)
    if err or d is None:
        raise PtoError(f"{what}: {err or 'дата не распознана'}")
    return d.isoformat()


# ---------- источники ----------

def _pages(path):
    raw = Path(path).read_bytes()
    if Path(path).suffix.lower() == ".json":
        out = json.loads(raw.decode("utf-8-sig"))
        if out.get("format") != "pto-reader-output/1":
            raise PtoError("источник JSON: ожидается вывод читателя pto-reader-output/1")
        pages = {}
        for b in out.get("blocks", []):
            pages.setdefault(int(b.get("page") or 1), []).append(b.get("text", ""))
        n = max(pages) if pages else 0
        return ["\n".join(pages.get(i, [])) for i in range(1, n + 1)]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PtoError("источник TXT: ожидается кодировка UTF-8")
    return text.split("\f")


def _edition(v, what):
    """исходная | изменение:<документ> | на:<дата> | пусто."""
    if not v:
        return ""
    if v == "исходная" or v.startswith("изменение:"):
        return v
    if v.startswith("на:"):
        return "на:" + _date(v[3:], what)
    raise PtoError(f"{what}: редакция источника «{v}» (исходная | изменение:<документ> | на:<дата>)")


def add_source(store, d, actor, case_dir=None):
    """Зарегистрировать нормативный источник (файл только читается и копируется). -> id.
    doc — документ реестра, текст которого содержит источник; edition — какую редакцию; url, retrieved,
    publisher — откуда и когда получен (для сетевых источников)."""
    require(store, actor, ("engineer",), "регистрация нормативного источника")
    key = (d.get("key") or "").strip()
    if not key:
        raise PtoError("нормативный источник без key")
    if d.get("kind") not in SOURCE_KINDS:
        raise PtoError(f"источник {key}: вид источника «{d.get('kind')}» (допустимо: {', '.join(SOURCE_KINDS)})")
    if store.one("SELECT id FROM norm_source WHERE key=?", (key,)):
        raise PtoError(f"нормативный источник «{key}» уже зарегистрирован")
    p = Path(d.get("file") or "")
    if not p.is_file():
        raise PtoError(f"источник {key}: файл не найден: {p}")
    sha = sha256_file(p)
    pages = _pages(p)
    sid = store.next_id("norm_source", "NS-")
    rel = f"norm_sources/{sid}{p.suffix.lower()}"
    dst = Path(case_dir or store.dir) / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(p, dst)
    if sha256_file(dst) != sha or sha256_file(p) != sha:
        raise PtoError(f"источник {key}: файл изменился при копировании")
    store.insert("norm_source", {"id": sid, "key": key, "kind": d["kind"], "title": d.get("title", ""),
                                 "file_name": p.name, "copy_path": rel, "sha256": sha, "pages": len(pages),
                                 "added_by": actor, "note": d.get("note", ""), "doc_key": d.get("doc") or None,
                                 "edition": _edition(d.get("edition"), f"источник {key}") or None,
                                 "url": d.get("url") or None, "retrieved": d.get("retrieved") or None,
                                 "publisher": d.get("publisher") or None})
    for i, t in enumerate(pages, 1):
        store.insert("norm_page", {"id": f"{sid}#{i}", "source_id": sid, "page": i, "text": t, "text_sha": sha256_text(t)})
    return sid


def verify_sources(store):
    res = {"источников": 0, "ошибки": []}
    for s in store.q("SELECT * FROM norm_source ORDER BY id"):
        res["источников"] += 1
        p = store.dir / s["copy_path"]
        if not p.is_file() or sha256_file(p) != s["sha256"]:
            res["ошибки"].append(f"{s['key']}: копия источника отсутствует или изменена")
    res["источники_не_изменены"] = not res["ошибки"]
    return res


def _marker(no):
    no = (no or "").strip()
    m = re.fullmatch(r"(?:ст\.?|статья)\s*(\d+(?:\.\d+)*)", no, re.I)
    if m:
        return r"Статья\s+" + re.escape(m.group(1)) + r"(?![\d])", "head"
    m = re.fullmatch(r"(?:гл\.?|глава)\s*(\d+(?:\.\d+)*)", no, re.I)
    if m:
        return r"Глава\s+" + re.escape(m.group(1)) + r"(?![\d])", "head"
    if re.fullmatch(r"\d+(?:\.\d+)*", no):
        return re.escape(no) + r"[.)](?!\d)", "num"
    return None, None


_NEXT_NUM = re.compile(r"(\d+(?:\.\d+)*)[.)](?!\d)\s")
_NEXT_HEAD = re.compile(r"(Статья\s+\d|Глава\s+\d|Раздел\s|Приложение|[IVXLC]+\.\s)")


def full_extent(all_text, start, text, no):
    """Полный ли пункт: текст начинается с номера пункта, перед ним — начало/пробел/кавычка, после — конец,
    закрывающая кавычка или следующий пункт того же или высшего уровня (не подпункт этого пункта)."""
    pat, kind = _marker(no)
    if not pat or not re.match(pat, text):
        return False
    if start > 0 and all_text[start - 1] not in " «\"„“(":
        return False
    rest = all_text[start + len(text):].lstrip()
    if not rest or rest[0] in "»\"“”":
        return True
    if kind == "num":
        m = _NEXT_NUM.match(rest)
        if m:
            g = m.group(1)
            return not (g == no or g.startswith(no + "."))
        return bool(_NEXT_HEAD.match(rest))
    return bool(re.match(r"(Статья\s+\d|Глава\s+\d|Раздел\s|Приложение)", rest))


def _covers(vf, vt, iso):
    return (not vf or vf <= iso) and (not vt or iso <= vt)


def _verify_text(store, text, src_key, page, what, clause=None, version=None, extent=None):
    """-> (source_id, статус): подтверждена | фрагмент | вторичный_источник. Дословная проверка цитаты на странице
    источника (Н01: полнота пункта; Н02: источник этого документа и этой редакции)."""
    src = store.one("SELECT * FROM norm_source WHERE key=?", (src_key,))
    if not src:
        raise PtoError(f"{what}: источник «{src_key}» не зарегистрирован (add-norm-source)")
    try:
        page = int(page)
    except (TypeError, ValueError):
        raise PtoError(f"{what}: не указана страница источника")
    pg = store.get("norm_page", f"{src['id']}#{page}")
    if not pg:
        raise PtoError(f"{what}: в источнике «{src_key}» нет страницы {page} (страниц: {src['pages']})")
    t = norm_ws(text)
    if not t or t not in norm_ws(pg["text"]):
        raise PtoError(f"{what}: цитата отсутствует дословно в источнике «{src_key}» на стр. {page} — "
                       f"текст пункта не принимается")
    if clause is not None:
        doc = store.get("norm_doc", clause["doc_id"])
        amend = store.get("norm_doc", version["amended_by"]) if version and version.get("amended_by") else None
        owners = {doc["key"]} | ({amend["key"]} if amend else set())
        linked = (src["doc_key"] in owners) or (not src["doc_key"] and src_key in
                                                 {doc["requisites_source"]} | ({amend["requisites_source"]} if amend else set()))
        if not linked:
            raise PtoError(f"{what}: источник «{src_key}» является текстом другого документа "
                           f"({src['doc_key'] or 'документ источника не указан и он не источник реквизитов'}), "
                           f"а пункт — к {doc['key']}")
        ed = src["edition"] or ""
        if ed == "исходная" and amend:
            raise PtoError(f"{what}: источник содержит исходную редакцию, а пункт — редакцию изменения {amend['key']}")
        if ed.startswith("изменение:") and (not amend or ed[len("изменение:"):] != amend["key"]):
            raise PtoError(f"{what}: источник — текст изменения {ed[len('изменение:'):]}, а редакция пункта — "
                           f"{amend['key'] if amend else 'исходная'}")
        if ed.startswith("на:") and not _covers(version.get("valid_from"), version.get("valid_to"), ed[3:]):
            raise PtoError(f"{what}: источник отражает редакцию на {ed[3:]}, а редакция пункта действует "
                           f"{version.get('valid_from') or '…'} — {version.get('valid_to') or '…'}")
    if src["kind"] not in VERIFYING:
        return src["id"], "вторичный_источник"
    if extent == "фрагмент" or clause is None:
        return src["id"], "фрагмент" if clause is not None else "подтверждена"
    pages = [norm_ws(p["text"]) for p in store.q("SELECT text FROM norm_page WHERE source_id=? AND page>=? ORDER BY page",
                                                  (src["id"], page))]
    all_text, first = " ".join(pages), len(pages[0])
    i = all_text.find(t)
    while 0 <= i <= first:
        if full_extent(all_text, i, t, clause["no"]):
            return src["id"], "подтверждена"
        i = all_text.find(t, i + 1)
    return src["id"], "фрагмент"


# ---------- реестр ----------

def unc(store, ref, kind, note, source="ядро"):
    if kind not in UNC_KINDS:
        raise PtoError(f"неопределённость {ref}: вид «{kind}» (допустимо: {', '.join(UNC_KINDS)})")
    if store.one("SELECT id FROM norm_unc WHERE ref=? AND kind=? AND note=?", (ref, kind, note)):
        return None
    uid = store.next_id("norm_unc", "NU-")
    store.insert("norm_unc", {"id": uid, "ref": ref, "kind": kind, "note": note, "source": source,
                              "status": "открыта", "date": today()})
    return uid


def _doc(store, key):
    d = store.one("SELECT * FROM norm_doc WHERE key=?", (key,))
    if not d:
        raise PtoError(f"нормативный документ «{key}» не найден в реестре")
    return d


def clause_key(doc, part, no):
    return f"{doc}|{part or ''}|{no}"


def clause_id(store, doc, part, no):
    c = store.one("SELECT id FROM norm_clause WHERE key=?", (clause_key(doc, part, no),))
    if not c:
        raise PtoError(f"пункт «{no}» ({part or 'без части'}) документа «{doc}» не найден в реестре")
    return c["id"]


def load_registry(store, reg, actor):
    """Загрузить реестр (внутри транзакции). Ошибка в любой записи — ничего не загружается."""
    require(store, actor, ("engineer",), "загрузка нормативного реестра")
    if not isinstance(reg, dict) or reg.get("format") != FORMAT:
        raise PtoError(f"реестр: формат должен быть «{FORMAT}»")
    cnt = {"документов": 0, "пунктов": 0, "редакций": 0, "текстов_подтверждено": 0, "неопределённостей": 0}
    for d in reg.get("documents", []):
        key = (d.get("key") or "").strip()
        if not key:
            raise PtoError("реестр: документ без key")
        if store.one("SELECT id FROM norm_doc WHERE key=?", (key,)):
            raise PtoError(f"реестр: документ «{key}» уже загружен")
        rs = d.get("requisites_status", "не_сверены")
        if rs not in REQ_STATUS:
            raise PtoError(f"документ {key}: requisites_status «{rs}» (допустимо: {', '.join(REQ_STATUS)})")
        if not (d.get("requisites_source") or "").strip():
            raise PtoError(f"документ {key}: не указано, откуда реквизиты (requisites_source)")
        if rs == "сверены_с_источником":
            src = store.one("SELECT kind FROM norm_source WHERE key=?", (d["requisites_source"],))
            if not src or src["kind"] not in VERIFYING:
                raise PtoError(f"документ {key}: «сверены_с_источником» требует зарегистрированный официальный или "
                               f"проверенный источник в requisites_source")
        force = d.get("force", "не_установлено")
        if force not in FORCE:
            raise PtoError(f"документ {key}: force «{force}» (допустимо: {', '.join(FORCE)})")
        did = store.next_id("norm_doc", "ND-")
        store.insert("norm_doc", {"id": did, "key": key, "kind": d.get("kind", ""), "issuer": d.get("issuer", ""),
                                  "number": d.get("number", ""), "date": _date(d.get("date"), f"документ {key}"),
                                  "title": d.get("title", ""),
                                  "valid_from": _date(d.get("valid_from"), f"документ {key}, valid_from"),
                                  "valid_to": _date(d.get("valid_to"), f"документ {key}, valid_to"),
                                  "requisites_status": rs, "requisites_source": d["requisites_source"],
                                  "force": force, "note": d.get("note", "")})
        cnt["документов"] += 1
        if rs != "сверены_с_источником":
            k = "реквизиты_по_вторичному_источнику" if rs == "по_вторичному_источнику" else "реквизиты_не_сверены"
            cnt["неопределённостей"] += bool(unc(store, key, k, f"реквизиты: {d['requisites_source']}"))
    for d in reg.get("documents", []):
        for a in d.get("amends", []):
            tgt = _doc(store, a.get("doc"))
            cls = [str(x) for x in a.get("clauses", [])]
            if not cls:
                raise PtoError(f"документ {d['key']}: изменение «{a.get('doc')}» без перечня пунктов — "
                               f"изменение не распространяется на документ целиком")
            store.insert("norm_amend", {"id": store.next_id("norm_amend", "NA-"), "doc_id": _doc(store, d["key"])["id"],
                                        "target_doc_id": tgt["id"], "part": a.get("part", ""), "clauses_json": _j(cls),
                                        "effective_from": _date(a.get("effective_from"),
                                                                f"изменение {d['key']} → {a.get('doc')}")})
    for c in reg.get("clauses", []):
        doc = _doc(store, c.get("doc"))
        part, no = c.get("part", "") or "", str(c.get("no", "")).strip()
        if not no:
            raise PtoError(f"реестр: пункт без номера в документе {doc['key']}")
        ck = clause_key(doc["key"], part, no)
        if store.one("SELECT id FROM norm_clause WHERE key=?", (ck,)):
            raise PtoError(f"реестр: пункт «{ck}» уже загружен")
        cid = store.next_id("norm_clause", "NC-")
        store.insert("norm_clause", {"id": cid, "key": ck, "doc_id": doc["id"], "part": part, "no": no,
                                     "title": c.get("title", "")})
        cnt["пунктов"] += 1
        amends = [a for a in store.q("SELECT * FROM norm_amend WHERE target_doc_id=?", (doc["id"],))
                  if (a["part"] or "") == part and no in json.loads(a["clauses_json"])]
        vers = []
        for v in c.get("versions", []):
            what = f"пункт {ck}, редакция «{v.get('label', '')}»"
            vf, vt = _date(v.get("valid_from"), what), _date(v.get("valid_to"), what)
            if vf and vt and vf > vt:
                raise PtoError(f"{what}: начало позже окончания")
            amended = None
            if v.get("amended_by"):
                ad = _doc(store, v["amended_by"])
                a = next((a for a in amends if a["doc_id"] == ad["id"]), None)
                if not a:
                    raise PtoError(f"{what}: пункт не указан в перечне изменяемых документом «{ad['key']}» — "
                                   f"изменение на другие пункты не распространяется")
                if vf != a["effective_from"]:
                    raise PtoError(f"{what}: дата начала редакции {vf or '—'} не совпадает с датой вступления "
                                   f"изменения {a['effective_from']}")
                amended = ad["id"]
            for o in vers:  # интервалы включительно, пустая граница — открытая
                if (not vf or not o[1] or vf <= o[1]) and (not o[0] or not vt or o[0] <= vt):
                    raise PtoError(f"{what}: интервал действия пересекается с редакцией «{o[2]}»")
            vers.append((vf, vt, v.get("label", "")))
            text, src_id, page, status = v.get("text") or "", None, None, "текст_отсутствует"
            if text and v.get("source"):
                src_id, status = _verify_text(store, text, v["source"], v.get("page"), what,
                                              store.get("norm_clause", cid),
                                              {"amended_by": amended, "valid_from": vf, "valid_to": vt}, v.get("extent"))
                page = int(v["page"])
            elif text:
                status = "не_проверена"
            vid = store.next_id("norm_text", "NT-")
            store.insert("norm_text", {"id": vid, "clause_id": cid, "label": v.get("label", ""), "valid_from": vf,
                                       "valid_to": vt, "amended_by": amended, "text": text, "source_id": src_id,
                                       "page": page, "status": status, "note": v.get("note", "")})
            cnt["редакций"] += 1
            cnt["текстов_подтверждено"] += status == "подтверждена"
            if status != "подтверждена":
                k = {"текст_отсутствует": "текст_отсутствует", "не_проверена": "текст_не_проверен",
                     "вторичный_источник": "вторичный_источник", "фрагмент": "текст_не_проверен"}[status]
                cnt["неопределённостей"] += bool(unc(store, f"{ck} / {v.get('label', '')}", k,
                                                     f"текст редакции: {status}"))
        for a in amends:
            if not any(r["amended_by"] == a["doc_id"] for r in store.q("SELECT amended_by FROM norm_text WHERE clause_id=?",
                                                                        (cid,))):
                ad = store.get("norm_doc", a["doc_id"])
                raise PtoError(f"пункт {ck}: изменён документом «{ad['key']}» с {a['effective_from']}, но нет редакции "
                               f"с amended_by = «{ad['key']}»")
    for u in reg.get("uncertainties", []):
        cnt["неопределённостей"] += bool(unc(store, u.get("ref", ""), u.get("kind", "иное"), u.get("note", ""), "реестр"))
    return cnt


def set_text(store, d, actor):
    """Внести текст редакции пункта, у которой текста ещё нет (из зарегистрированного источника)."""
    require(store, actor, ("engineer",), "внесение текста пункта")
    cid = clause_id(store, d.get("doc"), d.get("part", ""), d.get("no"))
    v = store.one("SELECT * FROM norm_text WHERE clause_id=? AND label=?", (cid, d.get("label", "")))
    if not v:
        raise PtoError(f"редакция «{d.get('label')}» пункта не найдена")
    if v["text"]:
        raise PtoError(f"текст редакции «{v['label']}» уже внесён — изменение не допускается (история сохраняется)")
    src_id, status = _verify_text(store, d.get("text"), d.get("source"), d.get("page"), f"редакция «{v['label']}»",
                                  store.get("norm_clause", cid), v, d.get("extent"))
    store.update("norm_text", v["id"], {"text": d["text"], "source_id": src_id, "page": int(d["page"]), "status": status})
    return status


# ---------- редакция по датам и уровень ----------

def select_version(store, cid, dates):
    """-> (редакция | None, статус, пояснение)."""
    c = store.get("norm_clause", cid)
    doc = store.get("norm_doc", c["doc_id"])
    if not dates:
        return None, "НЕТ_ДАТЫ", "даты работ/оформления не заданы — редакция не выбирается"
    vers = store.q("SELECT * FROM norm_text WHERE clause_id=? ORDER BY valid_from, id", (cid,))
    if not vers:
        return None, "РЕДАКЦИИ_НЕ_ЗАДАНЫ", "редакции пункта в реестре не заданы"
    chosen = {}
    for raw in dates:
        d, err = parse_date(raw)
        if err or d is None:
            return None, "ВОПРОС_РЕДАКЦИЯ_НЕ_УСТАНОВЛЕНА", f"дата «{raw}» не распознана"
        iso = d.isoformat()
        if (doc["valid_from"] and iso < doc["valid_from"]) or (doc["valid_to"] and iso > doc["valid_to"]):
            return None, "ДОКУМЕНТ_НЕ_ДЕЙСТВУЕТ", (f"на дату {raw} документ {doc['key']} не действует "
                                                   f"({doc['valid_from'] or '…'} — {doc['valid_to'] or '…'})")
        hit = [v for v in vers if (not v["valid_from"] or v["valid_from"] <= iso) and (not v["valid_to"] or iso <= v["valid_to"])]
        if len(hit) != 1:
            return None, "ВОПРОС_РЕДАКЦИЯ_НЕ_УСТАНОВЛЕНА", f"на дату {raw} действующих редакций пункта: {len(hit)}"
        chosen[raw] = hit[0]
    if len({v["id"] for v in chosen.values()}) > 1:
        return None, "ВОПРОС_РЕДАКЦИЯ_НЕОДНОЗНАЧНА", "даты относятся к разным редакциям: " + ", ".join(
            f"{k} → {v['label']}" for k, v in chosen.items())
    v = next(iter(chosen.values()))
    return v, "ОДНОЗНАЧНО", v["label"]


def _version_view(store, v):
    if not v:
        return None
    ad = store.get("norm_doc", v["amended_by"]) if v["amended_by"] else None
    src = store.get("norm_source", v["source_id"]) if v["source_id"] else None
    return {"id": v["id"], "label": v["label"], "valid_from": v["valid_from"], "valid_to": v["valid_to"],
            "amended_by": v["amended_by"], "amended_by_key": ad["key"] if ad else None, "status": v["status"],
            "source": src["key"] if src else None, "page": v["page"], "text": v["text"]}


def applicability_rows(store, version_id):
    return store.q("SELECT * FROM norm_appl WHERE text_id=? AND status='действует' ORDER BY id", (version_id,))


def clause_level(store, cid, dates, scope="", _depth=0):
    """-> {"B", "status", "version", "notes", "uncertainties"} — уровень основания по пункту реестра."""
    c = store.get("norm_clause", cid)
    doc = store.get("norm_doc", c["doc_id"])
    ref = f"{doc['key']} {c['part'] + ' ' if c['part'] else ''}п. {c['no']}"
    notes, uncs = [], []
    if doc["requisites_status"] != "сверены_с_источником":
        notes.append(f"реквизиты {doc['key']}: {doc['requisites_status']}")
    v, status, why = select_version(store, cid, dates)
    res = {"B": 1, "status": status, "version": _version_view(store, v), "ref": ref, "notes": notes,
           "uncertainties": uncs}
    if status != "ОДНОЗНАЧНО":
        uncs.append(f"{ref}: {why}")
        notes.append("B1: редакция на даты не установлена однозначно")
        return res
    if v["status"] != "подтверждена":
        uncs.append(f"{ref}, {v['label']}: текст пункта — {v['status']}")
        notes.append("B1: текст редакции не подтверждён официальным или проверенным источником как полный пункт"
                     if v["status"] != "фрагмент" else "B1: подтверждён только фрагмент пункта, а не полное требование")
        return res
    res["B"] = 2
    if doc["requisites_status"] != "сверены_с_источником":
        notes.append("B2: реквизиты документа не сверены — существование, идентичность и обязательность документа "
                     "не подтверждены, B3 невозможен")
        return res
    if doc["force"] == "рекомендательный":
        notes.append("B2: документ рекомендательный — требование не обязательное")
    if not (scope or "").strip():
        notes.append("B2: область применения основания не указана")
        return res
    for a in applicability_rows(store, v["id"]):
        if role_of(store, a["confirmed_by"]) == "engineer" and scope in json.loads(a["scope_json"]):
            ok, why = _obligation(store, doc, a, dates, _depth)
            if not ok:
                notes.append(f"B2: применимость подтверждена, но основание обязательности не действует: {why}")
                continue
            res["B"] = 3
            notes.append(f"B3: применимость подтвердил {a['confirmed_by']} ({a['date']}): {a['condition']}; "
                         f"обязательность — {why}")
            return res
    notes.append("B2: применимость к области «" + scope + "» не подтверждена инженером")
    return res


def _obligation(store, doc, a, dates, depth=0):
    """-> (действует ли основание обязательности, пояснение)."""
    bt = a.get("basis_type") or "сам_документ"
    if bt == "сам_документ":
        return (doc["force"] == "обязательный"), f"сам документ ({doc['force']})"
    if bt in ("договор", "проект"):
        return bool((a.get("basis_ref") or "").strip()), f"{bt}: {a.get('basis_ref')}"
    if bt == "норма_отсылка":
        ref = store.one("SELECT * FROM norm_clause WHERE key=?", (a.get("basis_ref"),))
        if not ref or depth > 3:
            return False, f"отсылка {a.get('basis_ref')}: пункт не найден"
        rd = store.get("norm_doc", ref["doc_id"])
        r = clause_level(store, ref["id"], dates, "", _depth=depth + 1)
        ok = r["B"] >= 2 and rd["force"] == "обязательный" and rd["requisites_status"] == "сверены_с_источником"
        return ok, f"отсылка {a.get('basis_ref')} (B{r['B']}, {rd['force']})"
    return False, f"неизвестное основание {bt}"


def confirm_applicability(store, d, actor):
    """Инженер подтверждает применимость редакции пункта (выбранной по датам) к областям scope."""
    require(store, actor, ("engineer",), "подтверждение применимости норматива")
    cid = clause_id(store, d.get("doc"), d.get("part", ""), d.get("no"))
    scope = [s.strip() for s in d.get("scope", []) if s and s.strip()]
    if not scope:
        raise PtoError("применимость: не указана область (scope)")
    if not (d.get("condition") or "").strip() or not (d.get("reason") or "").strip():
        raise PtoError("применимость: нужны условие применения и обоснование")
    doc = store.get("norm_doc", store.get("norm_clause", cid)["doc_id"])
    bt = d.get("basis_type") or "сам_документ"
    if bt not in OBLIGATION:
        raise PtoError(f"применимость: основание обязательности «{bt}» (допустимо: {', '.join(OBLIGATION)})")
    if bt == "сам_документ" and doc["force"] == "рекомендательный":
        raise PtoError(f"применимость: документ {doc['key']} рекомендательный — обязательным требованием не становится "
                       f"сам по себе (основание: договор, проект или отсылка обязательной нормы)")
    if bt == "сам_документ" and doc["force"] != "обязательный":
        raise PtoError(f"применимость: обязательность документа {doc['key']} ({doc['force']}) не установлена — укажите "
                       f"основание применения положения: норма_отсылка, договор или проект")
    if bt != "сам_документ" and not (d.get("basis_ref") or "").strip():
        raise PtoError(f"применимость: для основания «{bt}» нужна ссылка basis_ref (пункт нормы или реквизит документа)")
    v, status, why = select_version(store, cid, d.get("dates", []))
    if status != "ОДНОЗНАЧНО":
        raise PtoError(f"применимость: редакция на даты не установлена ({why})")
    if v["status"] != "подтверждена":
        raise PtoError(f"применимость: текст редакции «{v['label']}» не подтверждён источником как полный пункт — "
                       f"сначала нужен B2")
    if bt == "норма_отсылка":
        ok, why = _obligation(store, doc, {"basis_type": bt, "basis_ref": d["basis_ref"]}, d.get("dates", []))
        if not ok:
            raise PtoError(f"применимость: отсылочная норма должна быть пунктом обязательного документа со сверенными "
                           f"реквизитами не ниже B2 на те же даты ({why})")
    aid = store.next_id("norm_appl", "NAP-")
    store.insert("norm_appl", {"id": aid, "clause_id": cid, "text_id": v["id"], "scope_json": _j(scope),
                               "condition": d["condition"], "confirmed_by": actor, "date": today(),
                               "reason": d["reason"], "status": "действует", "basis_type": bt,
                               "basis_ref": d.get("basis_ref") or None})
    return aid


def report(store):
    docs = []
    for d in store.q("SELECT * FROM norm_doc ORDER BY id"):
        amends = []
        for a in store.q("SELECT * FROM norm_amend WHERE doc_id=?", (d["id"],)):
            amends.append({"документ": store.get("norm_doc", a["target_doc_id"])["key"], "часть": a["part"],
                           "пункты": json.loads(a["clauses_json"]), "с": a["effective_from"]})
        docs.append({"key": d["key"], "вид": d["kind"], "номер": d["number"], "дата": d["date"], "название": d["title"],
                     "действует": [d["valid_from"], d["valid_to"]], "реквизиты": d["requisites_status"],
                     "источник_реквизитов": d["requisites_source"], "сила": d["force"], "изменяет": amends})
    clauses = []
    for c in store.q("SELECT * FROM norm_clause ORDER BY id"):
        vs = [_version_view(store, v) for v in store.q("SELECT * FROM norm_text WHERE clause_id=? ORDER BY valid_from, id",
                                                       (c["id"],))]
        clauses.append({"пункт": c["key"], "редакции": [{k: v[k] for k in ("label", "valid_from", "valid_to",
                                                                         "amended_by_key", "status", "source", "page")}
                                                        for v in vs]})
    return {"документы": docs, "пункты": clauses,
            "источники": store.q("SELECT key, kind, title, file_name, sha256, pages, doc_key, edition, url, retrieved, "
                                 "publisher FROM norm_source ORDER BY id"),
            "сводка": {"пунктов": len(clauses), "редакций": sum(len(c["редакции"]) for c in clauses),
                       "полностью_подтверждено": sum(1 for c in clauses for v in c["редакции"] if v["status"] == "подтверждена"),
                       "фрагментов": sum(1 for c in clauses for v in c["редакции"] if v["status"] == "фрагмент"),
                       "без_текста": sum(1 for c in clauses for v in c["редакции"] if v["status"] == "текст_отсутствует")},
            "применимость": store.q("SELECT * FROM norm_appl ORDER BY id"),
            "неопределённости": store.q("SELECT * FROM norm_unc ORDER BY id"),
            "правило": "B выводится ядром: B2 — дословный текст действующей редакции из официального/проверенного "
                       "источника; B3 — плюс подтверждённая инженером применимость"}
