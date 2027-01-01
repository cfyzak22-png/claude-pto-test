"""Покрытие проверки: документ → страница → зона → поле.

Наличие текстового слоя не делает страницу проверенной. Страница «ПРОВЕРЕНА» — только если у каждой
зарегистрированной зоны есть итог и все ожидаемые поля страницы найдены или явно не найдены после полного
просмотра. Замечание «отсутствует» допускается только при полном (F2) покрытии зоны, где поле должно быть."""
from .util import PtoError
from .intake import current_dv

ZONE_STATUS = ("F2", "F1", "НЕ_ЧИТАЕТСЯ", "ВНЕ_ЗАДАЧИ")
FIELD_STATUS = ("НАЙДЕНО", "НЕ_НАЙДЕНО_ПОСЛЕ_ПОЛНОГО_ПРОСМОТРА", "НЕ_УСТАНОВЛЕНО")


def set_zone(store, z):
    dv = current_dv(store, z["doc"], z.get("vno"))
    st = z.get("status")
    if st is not None and st not in ZONE_STATUS:
        raise PtoError(f"зона {z.get('zone')}: статус «{st}» (допустимо: {', '.join(ZONE_STATUS)} или пусто)")
    zid = f"{dv}|{z['page']}|{z['zone']}"
    row = {"docversion_id": dv, "page": int(z["page"]), "zone": z["zone"], "status": st,
           "method": z.get("method", ""), "note": z.get("note", "")}
    if store.get("zone_cov", zid):
        store.update("zone_cov", zid, row)
    else:
        store.insert("zone_cov", {"id": zid, **row})
    return zid


def set_field(store, f):
    dv = current_dv(store, f["doc"], f.get("vno"))
    st = f.get("status", "НЕ_УСТАНОВЛЕНО")
    if st not in FIELD_STATUS:
        raise PtoError(f"поле {f.get('field')}: статус «{st}»")
    fid = f"{dv}|{f['field']}"
    row = {"docversion_id": dv, "field": f["field"], "page": int(f["page"]) if f.get("page") else None,
           "zone": f.get("zone", ""), "status": st, "note": f.get("note", "")}
    if store.get("field_cov", fid):
        store.update("field_cov", fid, row)
    else:
        store.insert("field_cov", {"id": fid, **row})
    return fid


def page_status(store, dv, page):
    """-> (ПРОВЕРЕНА | ПРОВЕРЕНА_ЧАСТИЧНО | НЕ_ПРОВЕРЕНА, причины)."""
    zones = store.q("SELECT * FROM zone_cov WHERE docversion_id=? AND page=?", (dv, page))
    why = []
    if not zones:
        return "НЕ_ПРОВЕРЕНА", ["зоны страницы не размечены"]
    open_z = [z["zone"] for z in zones if not z["status"]]
    if open_z:
        why.append("нет итога по зонам: " + ", ".join(open_z))
    fields = store.q("SELECT * FROM field_cov WHERE docversion_id=? AND page=?", (dv, page))
    open_f = [f["field"] for f in fields if f["status"] == "НЕ_УСТАНОВЛЕНО"]
    if open_f:
        why.append("не установлены поля: " + ", ".join(open_f))
    if why:
        return "НЕ_ПРОВЕРЕНА", why
    weak = [f"{z['zone']}={z['status']}" for z in zones if z["status"] in ("F1", "НЕ_ЧИТАЕТСЯ")]
    if weak:
        return "ПРОВЕРЕНА_ЧАСТИЧНО", ["прочитано не полностью: " + ", ".join(weak)]
    return "ПРОВЕРЕНА", []


def absence_allowed(store, dv, field):
    """Можно ли утверждать отсутствие поля. -> (bool, причина)."""
    fc = store.get("field_cov", f"{dv}|{field}")
    if not fc:
        return False, f"поле «{field}» не размечено в покрытии"
    if fc["status"] != "НЕ_НАЙДЕНО_ПОСЛЕ_ПОЛНОГО_ПРОСМОТРА":
        return False, f"поле «{field}»: статус покрытия {fc['status']}, полный просмотр не подтверждён"
    if not fc["page"] or not fc["zone"]:
        return False, f"поле «{field}»: не указаны страница и зона, где оно должно быть"
    z = store.get("zone_cov", f"{dv}|{fc['page']}|{fc['zone']}")
    if not z or z["status"] != "F2":
        return False, f"зона «{fc['zone']}» стр. {fc['page']} прочитана не на уровне F2"
    st, why = page_status(store, dv, fc["page"])
    if st != "ПРОВЕРЕНА":
        return False, f"страница {fc['page']}: {st} ({'; '.join(why)})"
    return True, ""


def summary(store):
    rows = []
    for dv in store.q("SELECT dv.id, d.lineage_key FROM docversion dv JOIN document d ON d.id=dv.document_id "
                      "WHERE d.current_dv=dv.id ORDER BY d.lineage_key"):
        pages = sorted({z["page"] for z in store.q("SELECT page FROM zone_cov WHERE docversion_id=?", (dv["id"],))})
        for p in pages:
            st, why = page_status(store, dv["id"], p)
            rows.append({"документ": dv["lineage_key"], "страница": p, "статус": st, "причины": "; ".join(why)})
        if not pages:
            rows.append({"документ": dv["lineage_key"], "страница": "", "статус": "НЕ_ПРОВЕРЕНА",
                         "причины": "покрытие не размечено"})
    return rows
