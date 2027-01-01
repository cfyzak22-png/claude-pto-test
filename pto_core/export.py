"""Экспорт единого реестра: 04_Свод_замечаний.json / .csv. Отчёты Word (01, 02) — этап P1;
здесь только машиночитаемый реестр с признаком допуска в 02 и причинами недопуска."""
import json
from pathlib import Path
from . import VERSION
from .util import write_csv, write_json, check_separate
from .gates import admit
from .coverage import summary as coverage_summary
from .intake import object_root, verify_immutability

CSV_FIELDS = ["ID", "статус", "класс", "раздел_02", "приоритет", "аудитория", "правило", "документы", "поле", "объект",
              "характеристика", "заголовок", "вопрос", "исправление", "значения_дословно", "доказательства",
              "причины_класса", "причины_недопуска", "серия"]


def _facts_view(store, ids):
    out = []
    for fid in ids:
        f = store.one("SELECT f.*, d.lineage_key, dv.vno FROM fact f JOIN docversion dv ON dv.id=f.docversion_id "
                      "JOIN document d ON d.id=dv.document_id WHERE f.id=?", (fid,))
        if not f:
            continue
        evs = []
        for eid in json.loads(f["evidence_json"]):
            e = store.get("evidence", eid)
            if e:
                evs.append({"ключ": e["key"], "стр_в_документе": e["page"], "зона": e["zone"],
                            "цитата": e["quote_raw"], "метод": e["method"], "цитата_подтверждена": e["quote_verified"],
                            "вырезка": e["crop_path"], "sha_вырезки": e["crop_sha"],
                            "источник": e["source"] or "agent", "запуск_читателя": e["reader_run_id"] or "",
                            "sha_входа": e["input_sha256"] or "", "поле": e["field_path"] or "",
                            "сверил": e["verified_by"] or "", "отпечаток_привязки": e["binding_sha"] or ""})
        out.append({"факт": f["key"], "документ": f["lineage_key"], "версия": f["vno"], "слой": f["layer"],
                    "поле": f["field_path"], "значение_дословно": f["value_raw"], "единица_дословно": f["unit_raw"],
                    "значение_норм": f["value_norm"], "способ_нормализации": f["norm_method"], "F": f["F"],
                    "L": f["link_level"], "флаги": json.loads(f["flags_json"]), "доказательства": evs})
    return out


def _review_state(store, iss):
    """Раздельный учёт: подтверждены ли факты текущего наблюдения и проверено ли текущее исправление (A02)."""
    from .gates import current_proposal, material_fp, fix_fp, latest_review, latest_decision
    p = current_proposal(store, iss)
    if not p:
        return {}
    fp, ffp = material_fp(store, p), fix_fp(store, p)
    out = {}
    for name, row in (("критик", latest_review(store, iss["id"])), ("инженер", latest_decision(store, iss["id"]))):
        if row:
            out[name] = {"запись": row["id"], "вердикт": row.get("verdict") or row.get("action"),
                         "факты_подтверждены": row["material_fp"] == fp, "исправление_проверено": row["fix_fp"] == ffp}
    return out


def build(store):
    issues = []
    for iss in store.q("SELECT * FROM issue ORDER BY provisional, id"):
        sec, why = admit(store, iss)
        anchor = json.loads(iss["anchor_json"])
        facts = _facts_view(store, json.loads(iss["fact_ids_json"] or "[]"))
        obs = store.get("observation", iss["last_obs"]) if iss["last_obs"] else None
        snap = json.loads(obs["snapshot_json"])["proposal"] if obs else {}
        tblocks = []
        for tid in snap.get("text_blocks", []):
            tb = store.get("text_block", tid)
            if tb:
                tblocks.append({"блок": tb["key"], "страница": tb["page"], "зона": tb["zone"], "метод": tb["method"],
                                "F": tb["F"], "цитата": snap.get("quote", ""), "контекст": snap.get("context", "")})
        issues.append({
            "ID": iss["id"], "псевдонимы": [a["id"] for a in store.q("SELECT id FROM issue_alias WHERE issue_id=?", (iss["id"],))],
            "статус": iss["status"], "класс": iss["klass"], "класс_предложенный": iss["klass_proposed"],
            "раздел_02": sec, "причины_недопуска": why, "причины_класса": json.loads(iss["reasons_json"] or "[]"),
            "приоритет": iss["priority"], "аудитория": iss["audience"], "правило": iss["rule"], "якорь": anchor,
            "якорь_ключ": iss["anchor_key"], "заголовок": iss["title"], "вопрос": iss["question"],
            "исправление": iss["fix_text"], "серия": iss["series_key"], "вывод": iss["conclusion"],
            "факты": facts, "текст": tblocks, "временный": bool(iss["provisional"]), "объединено_в": iss["merged_into"],
            "проверка": _review_state(store, iss),
            "история": store.q("SELECT run_id, field, old, new, reason FROM issue_history WHERE issue_id=? ORDER BY id",
                               (iss["id"],))})
    return {
        "версия_ядра": VERSION, "проверка": store.meta("name"), "префикс": store.meta("prefix"),
        "внимание": ("P0.1: реестр построен по загруженным манифестам. Содержимое PDF/DOCX/XLSX/DXF этим этапом "
                     "не читается; полноценная проверка исполнительной документации не выполнялась."),
        "замечания": issues,
        "конфликты": [{"объект": store.get("subject", c["subject_id"])["key"], "характеристика": c["attribute"],
                       "прогон": c["run_id"], "значения": json.loads(c["groups_json"])}
                      for c in store.q("SELECT * FROM conflict WHERE run_id=(SELECT MAX(run_id) FROM conflict)")],
        "не_сравнивалось": store.q("SELECT x.run_id, s.key AS объект, x.attribute, x.fact_a, x.fact_b, x.reason "
                                   "FROM xskip x JOIN subject s ON s.id=x.subject_id "
                                   "WHERE x.run_id=(SELECT MAX(run_id) FROM xskip) ORDER BY x.id"),
        "очередь_сопоставления": store.q("SELECT * FROM match_queue ORDER BY id"),
        "отклонено": store.q("SELECT run_id, anchor_json, reason FROM rejected ORDER BY id"),
        "покрытие": coverage_summary(store),
    }


def export(store, out_dir):
    out = check_separate(out_dir, object_root(store))
    out.mkdir(parents=True, exist_ok=True)
    data = build(store)
    data["неизменность_исходников"] = verify_immutability(store)
    write_json(out / "04_Свод_замечаний.json", data)
    rows = []
    for i in data["замечания"]:
        a = i["якорь"]
        rows.append({"ID": i["ID"], "статус": i["статус"], "класс": i["класс"], "раздел_02": i["раздел_02"] or "",
                     "приоритет": i["приоритет"], "аудитория": i["аудитория"], "правило": i["правило"],
                     "документы": " | ".join(a.get("lineages", [])), "поле": a.get("field", ""),
                     "объект": a.get("subject", ""), "характеристика": a.get("attribute", ""),
                     "заголовок": i["заголовок"], "вопрос": i["вопрос"], "исправление": i["исправление"],
                     "значения_дословно": " | ".join(f"{f['документ']}: «{f['значение_дословно']}»" for f in i["факты"])
                     or " | ".join(f"«{t['цитата']}»" for t in i["текст"]),
                     "доказательства": " | ".join(f"{e['ключ']} стр.{e['стр_в_документе']} «{e['цитата']}»"
                                                  for f in i["факты"] for e in f["доказательства"]),
                     "причины_класса": "; ".join(i["причины_класса"]), "причины_недопуска": "; ".join(i["причины_недопуска"]),
                     "серия": i["серия"]})
    write_csv(out / "04_Свод_замечаний.csv", rows, CSV_FIELDS)
    return out, data
