"""Происхождение данных (P0.2.1): запуски читателей, их вывод и привязка доказательств к конкретному чтению.

Контракт читателя (для P1): читатель обрабатывает ОДИН файл из описи и пишет JSON
  {"format": "pto-reader-output/1", "tool": ..., "tool_version": ..., "method": ..., "input_sha256": ...,
   "blocks": [{"page": <страница ФАЙЛА или null>, "zone": ..., "field_path": ..., "text": ...}, ...]}
Запуск регистрируется (раздел манифеста reader_runs или команда register-reader): ядро сверяет SHA-256 входа с
версией файла в описи и с самим файлом на диске, копирует вывод в папку проверки (readers/<RR>.json), записывает
SHA-256 вывода и каждый блок в журнал. Доказательство ссылается на блок вывода (через текстовый блок или напрямую),
и привязка (версия документа, файл и его SHA, страница, зона, поле, метод, запуск, блок, цитата) фиксируется
отпечатком binding_sha.

Источник доказательства ВЫВОДИТСЯ ядром, заявленный источник лишь сверяется:
  reader:<RR> — блок вывода зарегистрированного инструментального запуска;
  agent       — чтение моделью (метод визуально_модель*, инструмент-модель, запуск от участника с ролью агента)
                или чтение без зарегистрированного запуска: не выше F1;
  human       — метод «человек», verified_by — участник с действующей ролью инженера: F3.

Независимость двух запусков (для F2) — по методам И источникам чтения: разные запуски, разные инструменты
(после нормализации названия), разные каналы чтения (текстовый слой / изображение / родной файл) и разные файлы
вывода. Два запуска одного инструмента, два OCR одного изображения, копия вывода, повтор одного чтения — не
независимы. Сверка текстового слоя с видимым изображением (текстовый_слой + ocr одного места) — независима.

Ограничение P0.2.1 (честно): ядро не исполняет читателей само и не может доказать, какая программа сформировала
вывод; оно проверяет вход (SHA файла), неизменность вывода, место, поле, метод и разнообразие заявленных
инструментов и каналов. Исполнение читателей ядром — P1."""
import hashlib, json, re, shutil
from pathlib import Path
from .util import PtoError, canon, sha256_file, sha256_text, now
from .roles import role_of

FORMAT = "pto-reader-output/1"
MODEL_METHODS = ("визуально_модель", "визуально_модель_слепое")
READER_METHODS = ("текстовый_слой", "ocr", "визуально_модель", "визуально_модель_слепое", "docx_родной",
                  "xlsx_родной")
CHANNEL = {"текстовый_слой": "текстовый_слой", "ocr": "изображение", "визуально_модель": "изображение",
           "визуально_модель_слепое": "изображение", "docx_родной": "родной_файл", "xlsx_родной": "родной_файл"}
NATIVE_EXT = {"docx_родной": (".docx",), "xlsx_родной": (".xlsx", ".xlsm")}
MODEL_TOOL_RE = re.compile(r"claude|gpt|gemini|llm|vlm|model|модел|нейросет|agent|агент", re.I)


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)


def norm_tool(t):
    """Название инструмента без версии, регистра и разделителей: «Tesseract-OCR 5.3» ≡ «tesseract_ocr»."""
    t = re.sub(r"[\s_\-.]+", " ", (t or "").lower())
    t = re.sub(r"\b(v|ver|version)?\s*\d+(\s\d+)*\b", " ", t)
    return " ".join(t.split())


def norm_ws(s):
    return " ".join((s or "").split())


# ---- регистрация запуска ----

def _resolve_output(path, base_dir):
    p = Path(path)
    if not p.is_absolute() and base_dir:
        p = Path(base_dir) / p
    if not p.is_file():
        raise PtoError(f"вывод читателя не найден: {p}")
    return p


def register_run(store, d, actor, case_dir=None, base_dir=None):
    """Зарегистрировать запуск читателя. -> id запуска (RR-...)."""
    from .intake import object_root
    key = (d.get("key") or "").strip()
    if not key:
        raise PtoError("запуск читателя без key")
    if store.one("SELECT id FROM reader_run WHERE key=?", (key,)):
        raise PtoError(f"запуск читателя «{key}» уже зарегистрирован")
    reg_role = role_of(store, actor)
    if reg_role not in ("reader", "engineer"):
        raise PtoError(f"запуск {key}: регистрировать запуски читателей может только участник с ролью читателя или "
                       f"инженера; «{actor}» — {reg_role or 'роль не назначена'}")
    method = d.get("method")
    if method not in READER_METHODS:
        raise PtoError(f"запуск {key}: метод «{method}» (допустимо: {', '.join(READER_METHODS)})")
    tool = (d.get("tool") or "").strip()
    if not tool or not norm_tool(tool):
        raise PtoError(f"запуск {key}: не указан инструмент")
    if method not in MODEL_METHODS and MODEL_TOOL_RE.search(tool):
        raise PtoError(f"запуск {key}: инструмент «{tool}» — модель; чтение моделью нельзя заявить методом «{method}» "
                       f"(допустимо: {', '.join(MODEL_METHODS)})")
    launched = (d.get("launched_by") or "").strip()
    lrole = role_of(store, launched)
    if lrole not in ("reader", "engineer", "agent"):
        raise PtoError(f"запуск {key}: «{launched}» ({lrole or 'роль не назначена'}) не может запускать читателей")
    kind = "model" if (method in MODEL_METHODS or lrole == "agent") else "instrument"
    # вход: файл из описи, его текущая версия, SHA-256 — заявленный, в описи и на диске совпадают
    rel = d.get("file")
    src = store.one("SELECT * FROM source WHERE rel_path=?", (rel,))
    if not src:
        raise PtoError(f"запуск {key}: файл «{rel}» не найден в описи (выполните intake)")
    fv = store.get("fversion", src["current_fversion"])
    declared = (d.get("input_sha256") or "").lower()
    if declared != fv["sha256"]:
        raise PtoError(f"запуск {key}: SHA-256 входа {declared[:12] or '—'}… не совпадает с версией файла «{rel}» в описи "
                       f"({fv['sha256'][:12]}…): читатель работал с другим файлом")
    disk = object_root(store) / rel
    if not disk.is_file() or sha256_file(disk) != fv["sha256"]:
        raise PtoError(f"запуск {key}: файл «{rel}» на диске отличается от версии в описи — повторите intake")
    native_ok = 0
    if method in NATIVE_EXT:
        with open(disk, "rb") as fh:
            magic = fh.read(2)
        if not rel.lower().endswith(NATIVE_EXT[method]) or magic != b"PK":
            raise PtoError(f"запуск {key}: метод «{method}» допустим только для файлов {NATIVE_EXT[method]} (ZIP), "
                           f"а «{rel}» им не является")
        native_ok = 1
    # вывод
    out_path = _resolve_output(d.get("output") or "", base_dir)
    raw = out_path.read_bytes()
    try:
        out = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PtoError(f"запуск {key}: вывод читателя — некорректный JSON ({e})")
    if not isinstance(out, dict) or out.get("format") != FORMAT:
        raise PtoError(f"запуск {key}: формат вывода должен быть «{FORMAT}»")
    for fld, val in (("input_sha256", fv["sha256"]), ("method", method)):
        if str(out.get(fld, "")).lower() != str(val).lower():
            raise PtoError(f"запуск {key}: в выводе {fld} = «{out.get(fld)}», а в заявке запуска — «{val}»")
    if norm_tool(out.get("tool")) != norm_tool(tool):
        raise PtoError(f"запуск {key}: инструмент в выводе «{out.get('tool')}» не совпадает с заявленным «{tool}»")
    blocks = out.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise PtoError(f"запуск {key}: в выводе нет блоков")
    out_sha = hashlib.sha256(raw).hexdigest()
    params = d.get("params") or {}
    rid = store.next_id("reader_run", "RR-")
    rel_out = f"readers/{rid}.json"
    if case_dir is None:
        raise PtoError(f"запуск {key}: не задана папка проверки для копии вывода")
    dst = Path(case_dir) / rel_out
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out_path, dst)
    if sha256_file(dst) != out_sha:
        raise PtoError(f"запуск {key}: копия вывода не совпадает с исходным выводом")
    store.insert("reader_run", {
        "id": rid, "key": key, "tool": tool, "tool_version": str(d.get("tool_version", "")), "method": method,
        "channel": CHANNEL[method], "kind": kind, "input_fversion_id": fv["id"], "input_sha256": fv["sha256"],
        "params_json": _j(params), "params_sha256": sha256_text(canon(params)), "output_path": rel_out,
        "output_sha256": out_sha, "started": str(d.get("started", "")), "finished": str(d.get("finished", "")),
        "launched_by": launched, "registered_by": actor, "registered_ts": now(), "native_ok": native_ok,
        "n_blocks": len(blocks)})
    for i, b in enumerate(blocks):
        if not isinstance(b, dict) or not isinstance(b.get("text"), str) or not isinstance(b.get("zone", ""), str):
            raise PtoError(f"запуск {key}: блок {i} — нужны строки text и zone")
        pg = b.get("page")
        if pg is not None and (not isinstance(pg, int) or pg < 1):
            raise PtoError(f"запуск {key}: блок {i} — страница файла должна быть целым ≥ 1 или null")
        store.insert("reader_block", {"id": f"{rid}#{i}", "run_id": rid, "idx": i, "page": pg,
                                      "zone": b.get("zone", ""), "field_path": b.get("field_path", "") or "",
                                      "text_raw": b["text"], "text_sha": sha256_text(b["text"])})
    return rid


def run_by_key(store, key):
    r = store.one("SELECT * FROM reader_run WHERE key=?", (key,))
    if not r:
        raise PtoError(f"запуск читателя «{key}» не зарегистрирован")
    return r


# ---- места: страница файла ↔ страница документа ----

def doc_pages(store, dv, run):
    """-> список page_from мест документа dv в файле, прочитанном запуском. Пусто — запуск читал другой файл."""
    return [l["page_from"] for l in store.q("SELECT page_from FROM docloc WHERE docversion_id=? AND fversion_id=?",
                                            (dv, run["input_fversion_id"]))]


def block_doc_page(block_page, page_from):
    if block_page is None or page_from is None:
        return block_page
    return block_page - page_from + 1


def _fields_ok(a, b):
    from .facts import fields_compatible
    return fields_compatible(a or "", b or "")


def find_block(store, run, dv, page, zone, field_path="", quote=None, exact_text=None, raw_text=None,
               field_exact=False):
    """Блок вывода запуска в месте документа (страница документа, зона, совместимое поле), содержащий цитату
    (или равный тексту). -> блок или None."""
    pfs = doc_pages(store, dv, run)
    if not pfs:
        return None
    for b in store.q("SELECT * FROM reader_block WHERE run_id=? ORDER BY idx", (run["id"],)):
        if (b["zone"] or "") != (zone or ""):
            continue
        if not any(block_doc_page(b["page"], pf) == (int(page) if page not in (None, "") else None) for pf in pfs):
            continue
        if b["field_path"] and field_path and not _fields_ok(b["field_path"], field_path):
            continue
        if field_exact and nf(b["field_path"], b["zone"]) != nf(field_path, zone):
            continue
        if exact_text is not None and norm_ws(b["text_raw"]) != norm_ws(exact_text):
            continue
        if raw_text is not None and b["text_raw"] != raw_text:
            continue
        if quote is not None and (not quote or quote not in b["text_raw"]):
            continue
        return b
    return None


def check_run_hosts(store, run, dv, what):
    if not doc_pages(store, dv, run):
        raise PtoError(f"{what}: запуск {run['key']} читал файл, в котором нет этой версии документа "
                       f"(читатель работал с другим файлом)")


# ---- источник и привязка доказательства ----

def binding_sha(store, e):
    """Отпечаток привязки доказательства: версия документа, файл и SHA входа, страница, зона, поле, метод, запуск,
    блок вывода (и SHA его текста), цитата, источник, кто сверил."""
    run = store.get("reader_run", e["reader_run_id"]) if e.get("reader_run_id") else None
    blk = store.get("reader_block", e["reader_block_id"]) if e.get("reader_block_id") else None
    return sha256_text(canon([e["docversion_id"], run["input_fversion_id"] if run else None,
                              e.get("input_sha256") or None, e.get("page"), e.get("zone") or "",
                              e.get("field_path") or "", e["method"], e.get("reader_run_id") or None,
                              e.get("reader_block_id") or None, blk["text_sha"] if blk else None,
                              e.get("quote_raw") or "", e.get("source") or "", e.get("verified_by") or ""]))


def derive(store, e, tb, run_key=None):
    """Происхождение нового доказательства. -> поля: source, reader_run_id, reader_block_id, input_sha256,
    field_path, verified_by, quote_verified. Ошибка — если привязку проверить нельзя."""
    key, dv, method = e["key"], e["_dv"], e["method"]
    field = e.get("field_path") or ""
    if method == "человек":
        if tb or run_key:
            raise PtoError(f"доказательство {key}: метод «человек» не ссылается на вывод читателя")
        vb = (e.get("verified_by") or "").strip()
        if role_of(store, vb) != "engineer":
            raise PtoError(f"доказательство {key}: сверку с оригиналом (метод «человек», F3) подтверждает только "
                           f"участник с ролью инженера; «{vb or '—'}» — {role_of(store, vb) or 'роль не назначена'}")
        return {"source": "human", "reader_run_id": None, "reader_block_id": None, "input_sha256": None,
                "field_path": field, "verified_by": vb, "quote_verified": "человек"}
    run = blk = None
    if tb:
        if tb["reader_run_id"]:
            run = store.get("reader_run", tb["reader_run_id"])
            blk = store.get("reader_block", tb["reader_block_id"])
        if run_key and (not run or run["key"] != run_key):
            raise PtoError(f"доказательство {key}: запуск «{run_key}» не совпадает с запуском текстового блока")
        if field and tb["field_path"] and not _fields_ok(field, tb["field_path"]):
            raise PtoError(f"доказательство {key}: поле «{field}» не совпадает с полем текстового блока «{tb['field_path']}»")
        field = field or tb["field_path"] or ""
    elif run_key:
        run = run_by_key(store, run_key)
        if run["method"] != method:
            raise PtoError(f"доказательство {key}: метод «{method}» не совпадает с методом запуска {run_key} «{run['method']}»")
        check_run_hosts(store, run, dv, f"доказательство {key}")
        blk = find_block(store, run, dv, e.get("page"), e.get("zone") or "", field, quote=e.get("quote_raw") or "")
        if not blk:
            raise PtoError(f"доказательство {key}: в выводе запуска {run_key} нет блока на стр. {e.get('page')} зоны "
                           f"«{e.get('zone', '')}» (поле «{field}»), содержащего цитату дословно")
        field = field or blk["field_path"] or ""
    if not run:
        src = "agent"
    else:
        src = "agent" if run["kind"] == "model" else f"reader:{run['id']}"
    claimed = (e.get("source") or "").strip()
    if claimed:
        ok = claimed == src or (claimed == "reader" and src.startswith("reader:"))
        if not ok:
            raise PtoError(f"доказательство {key}: заявленный источник «{claimed}» не совпадает с происхождением, "
                           f"установленным ядром («{src}»)")
    return {"source": src, "reader_run_id": run["id"] if run else None, "reader_block_id": blk["id"] if blk else None,
            "input_sha256": run["input_sha256"] if run else None, "field_path": field, "verified_by": None,
            "quote_verified": "авто:дословно_в_выводе_читателя" if (run and not tb) else None}


def check_binding(store, e):
    """Перепроверка привязки сохранённого доказательства. -> (ok, причина)."""
    if e.get("binding_sha") != binding_sha(store, e):
        return False, "отпечаток привязки не совпадает (доказательство изменено после загрузки)"
    src = e.get("source") or "agent"
    if src == "human":
        if role_of(store, e.get("verified_by")) != "engineer":
            return False, f"сверивший «{e.get('verified_by')}» не имеет действующей роли инженера"
        return True, ""
    if not e.get("reader_run_id"):
        return (src == "agent"), "нет запуска читателя"
    run = store.get("reader_run", e["reader_run_id"])
    blk = store.get("reader_block", e["reader_block_id"]) if e.get("reader_block_id") else None
    if not run or not blk or blk["run_id"] != run["id"]:
        return False, "запуск или блок вывода не найден"
    fv = store.get("fversion", run["input_fversion_id"])
    if not fv or fv["sha256"] != run["input_sha256"] or e.get("input_sha256") != run["input_sha256"]:
        return False, "SHA-256 входа запуска не совпадает с версией файла"
    if not doc_pages(store, e["docversion_id"], run):
        return False, "запуск читал файл, в котором нет этой версии документа"
    if run["method"] != e["method"]:
        return False, "метод доказательства не совпадает с методом запуска"
    if (blk["zone"] or "") != (e.get("zone") or "") or (e.get("quote_raw") or "") not in blk["text_raw"]:
        return False, "зона или цитата не совпадают с блоком вывода"
    if sha256_text(blk["text_raw"]) != blk["text_sha"]:
        return False, "текст блока вывода изменён"
    expect = "agent" if run["kind"] == "model" else f"reader:{run['id']}"
    if src != expect:
        return False, f"источник «{src}» не соответствует запуску («{expect}»)"
    return True, ""


def evidence_reads(store, e, tb):
    """-> (вид, {id запусков}, примечание). вид: human | reader | agent | None (привязка не подтверждена).
    Доказательство через текстовый блок, подтверждённый независимым согласным чтением того же места, несёт оба
    запуска (так выражается сверка текстового слоя с видимым изображением)."""
    ok, why = check_binding(store, e)
    if not ok:
        return None, set(), f"{e['key']}: {why} — не учитывается"
    src = e.get("source") or "agent"
    if src == "human":
        return "human", set(), ""
    if src == "agent":
        return "agent", set(), f"{e['key']}: чтение агентом/моделью или без зарегистрированного запуска — не выше F1"
    runs = {e["reader_run_id"]}
    if tb and tb["reader_run_id"] == e["reader_run_id"] and "ЧТЕНИЯ_РАСХОДЯТСЯ" not in json.loads(tb["flags_json"]):
        for c in store.q("SELECT * FROM tb_confirm WHERE text_block_id=? AND agrees=1", (tb["id"],)):
            runs.add(c["reader_run_id"])
    return "reader", runs, ""


# ---- независимость ----

def independent(store, a_id, b_id):
    """-> (bool, причина). Независимость двух запусков: методы И источники чтения различны."""
    if a_id == b_id:
        return False, "одно и то же чтение"
    a, b = store.get("reader_run", a_id), store.get("reader_run", b_id)
    if not a or not b:
        return False, "запуск не найден"
    if "model" in (a["kind"], b["kind"]):
        return False, "чтение моделью не является независимым инструментальным чтением"
    if norm_tool(a["tool"]) == norm_tool(b["tool"]):
        return False, f"один инструмент «{a['tool']}» (повторный запуск не независим)"
    if a["channel"] == b["channel"]:
        return False, f"один источник чтения «{a['channel']}» (например, два OCR одного изображения)"
    if a["output_sha256"] == b["output_sha256"]:
        return False, "вывод запусков побайтно совпадает (копия одного чтения)"
    return True, ""


def nf(field, zone):
    """Поле чтения: пустое или равное зоне — чтение уровня зоны («»)."""
    return "" if not field or field == (zone or "") else field


def _covers(broad, narrow):
    return broad == "" or narrow == broad or narrow.startswith(broad + ".")


def _occurrences(value, value_type, text):
    from .normalize import norm_code, norm_text
    if value_type in ("code", "standard", "enum", "number", "quantity", "date"):
        v, t = norm_code(value), norm_code(text)
    else:
        v, t = norm_text(value), norm_text(text)
    return t.count(v) if v else 0


def read_of(store, e, tb, runs):
    """Чтение для расчёта F: место (документ, страница, зона), поле БЛОКА вывода (что прочитал читатель),
    текст блока, запуски."""
    if tb:
        field, text, zone = tb["field_path"], tb["text_raw"], tb["zone"]
    else:
        blk = store.get("reader_block", e["reader_block_id"]) if e.get("reader_block_id") else None
        field, text, zone = (blk["field_path"], blk["text_raw"], blk["zone"]) if blk else \
            (e.get("field_path"), e.get("quote_raw"), e.get("zone"))
    return {"group": (e["docversion_id"], e["page"], e["zone"] or ""), "zone": zone or "", "rf": nf(field, zone),
            "text": text or "", "runs": set(runs), "key": e["key"]}


def localizes(r, fact_field, value, value_type):
    """Указывает ли чтение на поле факта: чтение поля факта или его подполя — да; чтение более широкого поля или
    зоны — только если значение встречается в прочитанном тексте ровно один раз (повторяющиеся маркировки)."""
    ff = nf(fact_field, r["zone"])
    if not ff or r["rf"] == ff or (r["rf"] and _covers(ff, r["rf"])):
        return True
    if _covers(r["rf"], ff):
        return _occurrences(value, value_type, r["text"]) == 1
    return False


def same_place(a, b, value, value_type):
    """Два чтения одного места: та же страница и зона и то же поле; вложенные поля — только если более широкое
    чтение содержит значение ровно один раз. Разные подполя (п3.материал.1 / п3.материал.2) — разные места."""
    if a["group"] != b["group"]:
        return False
    if a["rf"] == b["rf"]:
        return True
    if _covers(a["rf"], b["rf"]):
        return _occurrences(value, value_type, a["text"]) == 1
    if _covers(b["rf"], a["rf"]):
        return _occurrences(value, value_type, b["text"]) == 1
    return False


def reads_F2(store, reads, fact_field, value, value_type, native_ok=True):
    """F2 по чтениям: родной файл, либо подтверждённый блок (два независимых запуска одного блока), либо два
    независимых запуска в чтениях одного места; каждое участвующее чтение указывает на поле факта."""
    reads = [r for r in reads if localizes(r, fact_field, value, value_type)]
    for r in reads:
        if native_ok and any(is_native(store, x) for x in r["runs"]):
            return True
        if has_independent_pair(store, r["runs"]):
            return True
    for i, a in enumerate(reads):
        for b in reads[i + 1:]:
            if same_place(a, b, value, value_type) and any(
                    independent(store, x, y)[0] for x in a["runs"] for y in b["runs"]):
                return True
    return False


def has_independent_pair(store, runs):
    runs = sorted(runs)
    return any(independent(store, x, y)[0] for i, x in enumerate(runs) for y in runs[i + 1:])


def is_native(store, run_id):
    r = store.get("reader_run", run_id)
    return bool(r and r["kind"] == "instrument" and r["native_ok"] == 1 and r["channel"] == "родной_файл")


# ---- текстовые блоки ----

def text_block_level(store, tb):
    """F текстового блока по происхождению. Отметка ВИДИМОСТЬ_ПРОВЕРЕНА уровень НЕ повышает (это метаданные):
    видимость доказывается согласным чтением того же места независимым запуском (подтверждение)."""
    flags = set(json.loads(tb["flags_json"] or "[]"))
    if "LAYER_MISMATCH" in flags:
        return 0
    if not tb["reader_run_id"]:
        return 1
    run = store.get("reader_run", tb["reader_run_id"])
    if not run or run["kind"] == "model":
        return 1
    if "ЧТЕНИЯ_РАСХОДЯТСЯ" in flags:
        return 1
    if is_native(store, run["id"]):
        return 2
    for c in store.q("SELECT * FROM tb_confirm WHERE text_block_id=? AND agrees=1", (tb["id"],)):
        if independent(store, run["id"], c["reader_run_id"])[0]:
            return 2
    return 1


def bind_text_block(store, b, dv):
    """Текстовый блок из вывода запуска: текст должен дословно совпадать с блоком вывода того же места."""
    run = run_by_key(store, b["reader_run"])
    if run["method"] != b["method"]:
        raise PtoError(f"текстовый блок {b['key']}: метод «{b['method']}» не совпадает с методом запуска «{run['method']}»")
    check_run_hosts(store, run, dv, f"текстовый блок {b['key']}")
    blk = find_block(store, run, dv, b.get("page"), b.get("zone", ""), b.get("field_path", ""), raw_text=b["text_raw"])
    if not blk:
        raise PtoError(f"текстовый блок {b['key']}: в выводе запуска {run['key']} нет блока с этим текстом на стр. "
                       f"{b.get('page')} зоны «{b.get('zone', '')}»")
    src = "agent" if run["kind"] == "model" else f"reader:{run['id']}"
    return {"source": src, "reader_run_id": run["id"], "reader_block_id": blk["id"]}


def confirm(store, c, actor):
    """Подтверждение текстового блока независимым чтением того же места. Совпадение текста (с точностью до
    пробелов) и независимость запусков — F2; расхождение текста фиксируется (ЧТЕНИЯ_РАСХОДЯТСЯ, не выше F1)."""
    tb = store.one("SELECT * FROM text_block WHERE key=?", (c.get("text_block"),))
    if not tb:
        raise PtoError(f"подтверждение: текстовый блок «{c.get('text_block')}» не найден")
    if not tb["reader_run_id"]:
        raise PtoError(f"подтверждение {tb['key']}: блок не привязан к запуску читателя — подтверждать нечего")
    run = run_by_key(store, c.get("reader_run"))
    if run["id"] == tb["reader_run_id"]:
        raise PtoError(f"подтверждение {tb['key']}: запуск {run['key']} — то же чтение, что и у блока")
    check_run_hosts(store, run, tb["docversion_id"], f"подтверждение {tb['key']}")
    ind, why = independent(store, tb["reader_run_id"], run["id"])
    if not ind:
        raise PtoError(f"подтверждение {tb['key']}: запуск {run['key']} не независим от чтения блока — {why}")
    if store.one("SELECT id FROM tb_confirm WHERE text_block_id=? AND reader_run_id=?", (tb["id"], run["id"])):
        raise PtoError(f"подтверждение {tb['key']} запуском {run['key']} уже записано")
    # блок того же места (страница, зона и ТО ЖЕ поле): сначала с тем же текстом, иначе первый — расхождение
    blk = (find_block(store, run, tb["docversion_id"], tb["page"], tb["zone"], tb["field_path"],
                      exact_text=tb["text_raw"], field_exact=True)
           or find_block(store, run, tb["docversion_id"], tb["page"], tb["zone"], tb["field_path"], field_exact=True))
    if not blk:
        raise PtoError(f"подтверждение {tb['key']}: в выводе запуска {run['key']} нет блока того же места")
    agrees = 1 if norm_ws(blk["text_raw"]) == norm_ws(tb["text_raw"]) else 0
    store.insert("tb_confirm", {"id": store.next_id("tb_confirm", "TBC-"), "text_block_id": tb["id"],
                                "reader_run_id": run["id"], "reader_block_id": blk["id"], "agrees": agrees,
                                "note": "" if agrees else "текст независимого чтения отличается"})
    upd = {}
    if not agrees:
        flags = sorted(set(json.loads(tb["flags_json"])) | {"ЧТЕНИЯ_РАСХОДЯТСЯ"})
        upd["flags_json"] = _j(flags)
        store.update("text_block", tb["id"], upd)
        tb = store.get("text_block", tb["id"])
    F = text_block_level(store, tb)
    if F != tb["F"]:
        store.update("text_block", tb["id"], {"F": F})
    return agrees, F


# ---- проверка происхождения целиком ----

def verify(store):
    """Перепроверка: копии вывода на месте и не изменены; SHA входа = версия файла; блоки, текстовые блоки,
    подтверждения и доказательства согласованы с выводом; привязки не изменены. Файлы только читаются."""
    res = {"запусков": 0, "доказательств": 0, "текстовых_блоков": 0, "ошибки": [], "без_происхождения": {}}
    for r in store.q("SELECT * FROM reader_run ORDER BY id"):
        res["запусков"] += 1
        p = store.dir / r["output_path"]
        if not p.is_file():
            res["ошибки"].append(f"{r['id']}: копия вывода отсутствует ({r['output_path']})")
            continue
        if sha256_file(p) != r["output_sha256"]:
            res["ошибки"].append(f"{r['id']}: копия вывода изменена")
            continue
        out = json.loads(p.read_bytes().decode("utf-8-sig"))
        fv = store.get("fversion", r["input_fversion_id"])
        if not fv or fv["sha256"] != r["input_sha256"] or str(out.get("input_sha256", "")).lower() != r["input_sha256"]:
            res["ошибки"].append(f"{r['id']}: SHA-256 входа не совпадает с версией файла")
        blocks = store.q("SELECT * FROM reader_block WHERE run_id=? ORDER BY idx", (r["id"],))
        ob = out.get("blocks") or []
        if len(blocks) != len(ob) or any(b["text_raw"] != o.get("text") or (b["zone"] or "") != o.get("zone", "")
                                         or b["page"] != o.get("page") for b, o in zip(blocks, ob)):
            res["ошибки"].append(f"{r['id']}: блоки в базе не совпадают с выводом читателя")
    for tb in store.q("SELECT * FROM text_block ORDER BY id"):
        res["текстовых_блоков"] += 1
        if tb["reader_run_id"]:
            blk = store.get("reader_block", tb["reader_block_id"])
            if not blk or blk["text_raw"] != tb["text_raw"]:
                res["ошибки"].append(f"{tb['key']}: текст блока не совпадает с выводом запуска")
        else:
            res["без_происхождения"].setdefault("текстовые_блоки", []).append(tb["key"])
        if text_block_level(store, tb) != tb["F"]:
            res["ошибки"].append(f"{tb['key']}: F={tb['F']} не соответствует происхождению ({text_block_level(store, tb)})")
    for e in store.q("SELECT * FROM evidence ORDER BY id"):
        res["доказательств"] += 1
        ok, why = check_binding(store, e)
        if not ok:
            res["ошибки"].append(f"{e['key']}: {why}")
        if (e["source"] or "agent") == "agent":
            res["без_происхождения"].setdefault("доказательства_агент_или_без_запуска", []).append(e["key"])
    res["происхождение_подтверждено"] = not res["ошибки"]
    res["ограничение"] = ("ядро не исполняет читателей само (P1): проверяются вход (SHA файла), неизменность вывода, "
                          "место, поле, метод и разнообразие заявленных инструментов и каналов чтения")
    return res
