"""Адаптер синтетических манифестов P0.1 к контракту происхождения P0.2.1 (только для тестов).

В P0.1 манифест сам заявлял чтения: метод, отметку ВИДИМОСТЬ_ПРОВЕРЕНА. В P0.2.1 ядро принимает уровень F только
по зарегистрированным запускам читателей. Адаптер выражает смысл синтетических данных P0.1 явно:
  * текстовый блок метода M — блок вывода запуска «synthetic-<M>» по файлу документа;
  * отметка ВИДИМОСТЬ_ПРОВЕРЕНА («текстовый слой сверен с видимым изображением») — дополнительный запуск
    synthetic-ocr того же файла, прочитавший то же место тем же текстом, и запись confirmations;
  * доказательство без текстового блока (ocr, визуально_модель, …) — блок вывода запуска своего метода с цитатой;
    чтение моделью регистрируется инструментом-моделью и остаётся источником agent (F1);
  * «человек» — без изменений (verified_by должен иметь роль инженера).
Адаптер не повышает уровни сам: всё проверяет ядро (SHA входа, место, независимость). Синтетические «читатели»
не читают файлы — их вывод сформирован из данных манифеста; это испытание механизма, а не чтения документов."""
import copy, hashlib, json
from pathlib import Path

TOOLS = {"текстовый_слой": "synthetic-pdf-text", "ocr": "synthetic-ocr", "визуально_модель": "synthetic-vision-model",
         "визуально_модель_слепое": "synthetic-vision-model-blind", "docx_родной": "synthetic-office-xml",
         "xlsx_родной": "synthetic-office-xml"}
SHORT = {"текстовый_слой": "layer", "ocr": "ocr", "визуально_модель": "vis", "визуально_модель_слепое": "blind",
         "docx_родной": "docx", "xlsx_родной": "xlsx"}
READER = "читатель"


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _locator(m, store):
    docs = {}
    for d in m.get("documents", []):
        for v in d.get("versions", []):
            docs[d["lineage_key"]] = (v["file"], v.get("page_from"))

    def loc(lineage):
        if lineage in docs:
            return docs[lineage]
        r = store.one("SELECT s.rel_path, l.page_from FROM document d JOIN docloc l ON l.docversion_id=d.current_dv "
                      "JOIN fversion fv ON fv.id=l.fversion_id JOIN source s ON s.id=fv.source_id "
                      "WHERE d.lineage_key=? AND s.current_fversion=fv.id ORDER BY l.id DESC LIMIT 1", (lineage,))
        return (r["rel_path"], r["page_from"]) if r else None
    return loc


def adapt(m, store, obj_root, out_dir, tag):
    m = copy.deepcopy(m)
    loc = _locator(m, store)
    runs = {}

    def block(lineage, method, page, zone, field, text):
        where = loc(lineage)
        if not where or method not in TOOLS:
            return None
        file, pf = where
        r = runs.setdefault((file, method), {"key": f"{tag}-{SHORT[method]}-{len(runs) + 1}", "file": file,
                                             "method": method, "blocks": []})
        fp = (pf + int(page) - 1) if (pf and page not in (None, "")) else (int(page) if page not in (None, "") else None)
        b = {"page": fp, "zone": zone or "", "field_path": field or "", "text": text}
        if b not in r["blocks"]:
            r["blocks"].append(b)
        return r["key"]

    confirmations = []
    for tb in m.get("text_blocks", []):
        if tb.get("reader_run") or not isinstance(tb.get("text_raw"), str):
            continue
        k = block(tb.get("doc"), tb.get("method"), tb.get("page"), tb.get("zone", ""), tb.get("field_path", ""),
                  tb["text_raw"])
        if not k:
            continue
        tb["reader_run"] = k
        if tb["method"] == "текстовый_слой" and "ВИДИМОСТЬ_ПРОВЕРЕНА" in tb.get("flags", []):
            ok = block(tb["doc"], "ocr", tb.get("page"), tb.get("zone", ""), tb.get("field_path", ""), tb["text_raw"])
            confirmations.append({"text_block": tb["key"], "reader_run": ok})
    for e in m.get("evidence", []):
        if e.get("text_block") or e.get("reader_run") or e.get("method") == "человек" or not e.get("quote_raw"):
            continue
        k = block(e.get("doc"), e.get("method"), e.get("page"), e.get("zone", ""), e.get("field_path", ""),
                  e["quote_raw"])
        if k:
            e["reader_run"] = k
    decls = []
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for (file, method), r in runs.items():
        p = Path(obj_root) / file
        sha = _sha(p) if p.is_file() else "0" * 64
        out = {"format": "pto-reader-output/1", "tool": TOOLS[method], "tool_version": "0", "method": method,
               "input_sha256": sha, "blocks": r["blocks"]}
        op = out_dir / f"{r['key']}.json"
        op.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        decls.append({"key": r["key"], "tool": TOOLS[method], "tool_version": "0", "method": method, "file": file,
                      "input_sha256": sha, "output": str(op), "launched_by": READER})
    if decls:
        m["reader_runs"] = decls + list(m.get("reader_runs", []))
    if confirmations:
        m["confirmations"] = list(m.get("confirmations", [])) + confirmations
    return m
