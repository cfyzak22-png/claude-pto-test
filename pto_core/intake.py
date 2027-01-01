"""Приёмка: опись исходной папки (только чтение), SHA-256, версии файлов, логические документы и их версии.

Source — путь файла в исходной папке; FVersion — конкретное содержимое (SHA-256) этого пути.
Document — логический документ (lineage: «АОСР-4»), DocVersion — версия его содержания, DocLoc — где эта версия
лежит (файл и страницы). Перестановка страниц сводного PDF меняет только DocLoc, если отпечаток содержания
(content_fp) прежний; страницы доказательств указываются ОТНОСИТЕЛЬНО документа и поэтому не «съезжают»."""
import os
from pathlib import Path
from .util import PtoError, sha256_file, now

SKIP_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}
LAYERS = ("ИД", "РД", "изменение_РД", "смета", "документ_качества", "согласование", "иное")


def _is_link(p):
    try:
        return p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())
    except OSError:
        return True


def scan(root):
    """-> (файлы [(rel, path)], пропуски [(rel, причина)]). Ссылки и точки соединения не обходятся (как в 1.3.5)."""
    root = Path(root)
    files, skipped = [], []
    for dp, dn, fn in os.walk(root):
        d = Path(dp)
        keep = []
        for name in sorted(dn):
            p = d / name
            if _is_link(p):
                skipped.append((p.relative_to(root).as_posix(), "символическая ссылка или точка соединения"))
            else:
                keep.append(name)
        dn[:] = keep
        for name in sorted(fn):
            p = d / name
            rel = p.relative_to(root).as_posix()
            if _is_link(p):
                skipped.append((rel, "символическая ссылка"))
            elif name.startswith("~$") or name.lower() in SKIP_NAMES:
                skipped.append((rel, "служебный или временный файл"))
            else:
                files.append((rel, p))
    return files, skipped


def object_root(store):
    r = store.meta("object_root")
    if not r:
        raise PtoError("в проверке не задана исходная папка")
    return Path(r)


def new_run(store, kind, actor, params=None, scope=None):
    rid = store.next_id("run", "RUN-", 5)
    store.insert("run", {"id": rid, "kind": kind, "ts": now(), "actor": actor,
                         "params_json": _j(params or {}), "scope_json": _j(scope or {}), "result_json": "{}"})
    return rid


def _j(x):
    import json
    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)


def intake(store, actor="инженер"):
    from .roles import require
    require(store, actor, ("engineer",), "опись исходной папки")
    root = object_root(store)
    if not root.is_dir():
        raise PtoError(f"исходная папка не найдена: {root}")
    files, skipped = scan(root)
    hashed = [(rel, p, sha256_file(p), p.stat().st_size, int(p.stat().st_mtime)) for rel, p in files]
    stats = {"новых_файлов": 0, "новых_версий": 0, "без_изменений": 0, "отсутствуют": 0, "пропущено": len(skipped)}
    with store.tx("intake", actor):
        rid = new_run(store, "intake", actor, {"root": str(root)})
        seen = set()
        for rel, p, h, size, mtime in hashed:
            seen.add(rel)
            src = store.one("SELECT * FROM source WHERE rel_path=?", (rel,))
            if src is None:
                sid = store.next_id("source", "SRC-")
                store.insert("source", {"id": sid, "rel_path": rel, "current_fversion": None, "status": "есть"})
                fv = _add_fversion(store, sid, h, size, mtime, rid, None)
                store.update("source", sid, {"current_fversion": fv})
                stats["новых_файлов"] += 1
                continue
            cur = store.get("fversion", src["current_fversion"])
            if cur["sha256"] != h:
                fv = _add_fversion(store, src["id"], h, size, mtime, rid, cur["id"])
                store.update("fversion", cur["id"], {"status": "заменена"})
                store.update("source", src["id"], {"current_fversion": fv, "status": "есть"})
                stats["новых_версий"] += 1
            else:
                if src["status"] != "есть":
                    store.update("source", src["id"], {"status": "есть"})
                stats["без_изменений"] += 1
        for src in store.q("SELECT * FROM source WHERE status='есть'"):
            if src["rel_path"] not in seen:
                store.update("source", src["id"], {"status": "отсутствует"})
                stats["отсутствуют"] += 1
        for rel, why in skipped:
            if not store.one("SELECT id FROM skipped WHERE rel_path=? AND reason=?", (rel, why)):
                store.insert("skipped", {"id": store.next_id("skipped", "SKP-"), "run_id": rid, "rel_path": rel,
                                         "reason": why})
        store.update("run", rid, {"result_json": _j(stats)})
    return rid, stats


def _add_fversion(store, sid, h, size, mtime, rid, supersedes):
    fv = store.next_id("fversion", "FV-")
    store.insert("fversion", {"id": fv, "source_id": sid, "sha256": h, "size": size, "mtime": str(mtime),
                              "run_id": rid, "supersedes": supersedes, "status": "действует"})
    return fv


def verify_immutability(store):
    """Сверка текущих файлов исходной папки с последними зарегистрированными версиями. Файлы только читаются."""
    root = object_root(store)
    res = {"проверено": 0, "изменены": [], "отсутствуют": [], "незарегистрированные": []}
    files, _ = scan(root) if root.is_dir() else ([], [])
    present = {rel: p for rel, p in files}
    for src in store.q("SELECT * FROM source WHERE status='есть'"):
        fv = store.get("fversion", src["current_fversion"])
        p = present.get(src["rel_path"])
        res["проверено"] += 1
        if p is None:
            res["отсутствуют"].append(src["rel_path"])
        elif sha256_file(p) != fv["sha256"]:
            res["изменены"].append(src["rel_path"])
    known = {s["rel_path"] for s in store.q("SELECT rel_path FROM source")}
    res["незарегистрированные"] = sorted(set(present) - known)
    res["исходники_не_изменены"] = not (res["изменены"] or res["отсутствуют"])
    return res


# ---- логические документы ----

def add_document(store, d):
    key = d.get("lineage_key")
    if not key:
        raise PtoError("документ без lineage_key")
    if d.get("layer", "ИД") not in LAYERS:
        raise PtoError(f"документ {key}: неизвестный слой «{d.get('layer')}» (допустимо: {', '.join(LAYERS)})")
    from .normalize import norm_code
    ex = store.one("SELECT * FROM document WHERE lineage_key=?", (key,))
    if ex:
        return ex["id"], False
    did = store.next_id("document", "DOC-")
    store.insert("document", {"id": did, "lineage_key": key, "doc_type": d.get("doc_type", ""),
                              "number_raw": d.get("number_raw", ""), "number_norm": norm_code(d.get("number_raw", "")),
                              "title": d.get("title", ""), "layer": d.get("layer", "ИД"), "current_dv": None})
    return did, True


def link_version(store, lineage_key, file_rel, page_from=None, page_to=None, content_fp=None, run_id=None):
    """Привязать документ к файлу и страницам. Если отпечаток содержания совпадает с текущей версией —
    добавляется только новое расположение; иначе создаётся новая версия документа (vno+1)."""
    doc = store.one("SELECT * FROM document WHERE lineage_key=?", (lineage_key,))
    if not doc:
        raise PtoError(f"документ «{lineage_key}» не зарегистрирован")
    src = store.one("SELECT * FROM source WHERE rel_path=?", (file_rel,))
    if not src:
        raise PtoError(f"файл «{file_rel}» не найден в описи (выполните intake)")
    fv = store.get("fversion", src["current_fversion"])
    if not content_fp:
        # без отпечатка содержания любая новая версия файла считается новой версией документа (консервативно)
        content_fp = f"sha:{fv['sha256']}:{page_from}-{page_to}"
    cur = store.get("docversion", doc["current_dv"]) if doc["current_dv"] else None
    if cur and cur["content_fp"] == content_fp:
        dv = cur["id"]
        changed = False
    else:
        dv = store.next_id("docversion", "DV-")
        store.insert("docversion", {"id": dv, "document_id": doc["id"], "vno": (cur["vno"] + 1) if cur else 1,
                                    "content_fp": content_fp, "supersedes": cur["id"] if cur else None,
                                    "run_id": run_id})
        store.update("document", doc["id"], {"current_dv": dv})
        changed = True
    loc = store.one("SELECT id FROM docloc WHERE docversion_id=? AND fversion_id=? AND page_from IS ? AND page_to IS ?",
                    (dv, fv["id"], page_from, page_to))
    if not loc:
        store.insert("docloc", {"id": store.next_id("docloc", "LOC-"), "docversion_id": dv, "fversion_id": fv["id"],
                                "page_from": page_from, "page_to": page_to, "run_id": run_id})
    return dv, changed


def current_dv(store, lineage_key, vno=None):
    doc = store.one("SELECT * FROM document WHERE lineage_key=?", (lineage_key,))
    if not doc:
        raise PtoError(f"документ «{lineage_key}» не зарегистрирован")
    if vno is None:
        if not doc["current_dv"]:
            raise PtoError(f"у документа «{lineage_key}» нет версии (link-version)")
        return doc["current_dv"]
    dv = store.one("SELECT id FROM docversion WHERE document_id=? AND vno=?", (doc["id"], vno))
    if not dv:
        raise PtoError(f"у документа «{lineage_key}» нет версии {vno}")
    return dv["id"]


def dv_info(store, dv_id):
    return store.one("SELECT dv.*, d.lineage_key, d.layer, d.doc_type, d.current_dv FROM docversion dv "
                     "JOIN document d ON d.id=dv.document_id WHERE dv.id=?", (dv_id,))
