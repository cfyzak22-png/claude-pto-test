"""Миграция базы проверки: схема 3 (P0.1-final) или 4 (P0.2.1) → схема 5 (P0.2.2).

Из схемы 4 (P0.2.1) переход 4 → 5 только добавляет нормативный реестр (новые таблицы, столбцы basis для связи
с пунктом реестра): прежние записи не изменяются, событие миграции записывает действующий инженер проверки.
Из схемы 3 выполняется всё описанное ниже (переход 3 → 4 и 4 → 5 одним событием).

Порядок (исходная база не изменяется до полной проверки результата):
  1. проверка целостности журнала схемы 3 (verify_log) — при нарушении миграция не выполняется;
  2. снимок: события (номер, хеш), ID и содержимое всех таблиц по столбцам схемы 3;
  3. рабочая копия pto.db и anchors.log во временной папке внутри проверки;
  4. ALTER TABLE ADD COLUMN (столбцы схемы 4 добавляются в конец таблиц), новые таблицы (role, reader_run, ...);
  5. одно событие журнала schema.migrate_3_4: версия схемы, первый инженер (роль), происхождение прежних
     доказательств (agent — без зарегистрированного запуска; human — метод «человек», сверивший — из примечания),
     отпечатки привязки;
  6. проверка копии: verify_log, неизменность прежних событий (номера и хеши), ID и содержимого таблиц по столбцам
     схемы 3 (кроме служебных записей meta), сохранность Review/Decision;
  7. исходные файлы сохраняются как pto.v3.bak.db / anchors.v3.bak.log, копия занимает их место.
Уровни F прежних фактов миграция НЕ пересчитывает (прежние решения привязаны к материалу наблюдения): отчёт
перечисляет факты F≥2 без подтверждённого происхождения; пересчёт — отдельной командой инженера recompute-levels."""
import json, os, re, shutil
from pathlib import Path
from . import SCHEMA_VERSION, VERSION
from .store import Store, SCHEMA, STATE_TABLES, ADDED_COLUMNS
from .util import PtoError, canon, sha256_text, now
from .roles import bootstrap, role_of
from . import provenance as P

SERVICE_META = ("schema_version", "core_version", "migration_3_4", "migration_3_5", "migration_4_5", "migration_3_6",
                "migration_4_6", "migration_5_6", "migration_3_7", "migration_4_7", "migration_5_7", "migration_6_7",
                "ctr:role")


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _snapshot(store, cols_by_table=None):
    con = store.con
    have = _tables(con)
    cols = cols_by_table or {t: [r[1] for r in con.execute(f"PRAGMA table_info({t})")] for t in STATE_TABLES if t in have}
    snap = {"events": [(e["seq"], e["hash"]) for e in store.q("SELECT seq, hash FROM event ORDER BY seq")],
            "cols": cols, "ids": {}, "rows": {}}
    for t, cs in cols.items():
        rows = [list(r) for r in con.execute(f"SELECT {','.join(cs)} FROM {t} ORDER BY id")]
        if t == "meta":
            rows = [r for r in rows if r[0] not in SERVICE_META]
        snap["ids"][t] = [r[0] for r in rows]
        snap["rows"][t] = sha256_text(canon(rows))
    return snap


def _free(path):
    p = Path(path)
    if not p.exists():
        return p
    return p.with_name(f"{p.stem}.{now().replace(':', '-')}{p.suffix}")


def migrate(case_dir, engineer):
    case = Path(case_dir)
    s = Store.open(case, any_schema=True)
    try:
        sv = s.meta("schema_version")
        if sv == str(SCHEMA_VERSION):
            raise PtoError(f"база уже в схеме {SCHEMA_VERSION}")
        if sv not in ("3", "4", "5", "6"):
            raise PtoError(f"миграция поддерживается только из схемы 3, 4, 5 или 6 (в базе: {sv})")
        if sv != "3" and role_of(s, engineer) != "engineer":
            raise PtoError(f"миграция схемы {sv}: событие записывает действующий инженер проверки; «{engineer}» им не является")
        pre = s.verify_log()
        if not pre["целостность_подтверждена"]:
            raise PtoError(f"журнал схемы {sv} не прошёл проверку целостности — миграция не выполняется: "
                           + "; ".join(pre["ошибки"]))
        before = _snapshot(s)
        old_core = s.meta("core_version")
        history = {"review": sorted({r["actor"] for r in s.q("SELECT actor FROM review")}),
                   "decision": sorted({r["actor"] for r in s.q("SELECT actor FROM decision")})}
        counts = {t: s.one(f"SELECT COUNT(*) n FROM {t}")["n"] for t in ("review", "decision", "issue", "fact",
                                                                       "evidence", "event")}
    finally:
        s.close()
    old = int(sv)
    work = case / f".migrate_{old}_{SCHEMA_VERSION}"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    try:
        shutil.copyfile(case / "pto.db", work / "pto.db")
        if (case / "anchors.log").exists():
            shutil.copyfile(case / "anchors.log", work / "anchors.log")
        w = Store.open(work, any_schema=True)
        try:
            for ver, tables in sorted(ADDED_COLUMNS.items()):
                if ver <= old:
                    continue
                for t, cols in tables.items():
                    have = {r[1] for r in w.con.execute(f"PRAGMA table_info({t})")}
                    if not have:
                        continue  # таблицы ещё нет — будет создана из SCHEMA со всеми столбцами
                    for c in cols:
                        if c not in have:
                            w.con.execute(f"ALTER TABLE {t} ADD COLUMN {c} TEXT")
            w.con.executescript(SCHEMA)
            legacy = {"агент_или_без_запуска": 0, "человек": 0, "сверившие": set()}
            with w.tx(f"schema.migrate_{old}_{SCHEMA_VERSION}", engineer):
                w.update("meta", "schema_version", {"value": str(SCHEMA_VERSION)})
                w.update("meta", "core_version", {"value": VERSION})
                w.insert("meta", {"id": f"migration_{old}_{SCHEMA_VERSION}", "value": canon(
                    {"из": old, "в": SCHEMA_VERSION, "ядро_до": old_core, "ядро": VERSION, "дата": now(),
                     "копия": f"pto.v{old}.bak.db"})})
                if old == 3:
                    _from_v3(w, engineer, legacy)
            post = w.verify_log()
            after = _snapshot(w, before["cols"])
            lacking, left = _provenance_effects(w) if old == 3 else ([], [])
        finally:
            w.close()
        problems = []
        if not post["целостность_подтверждена"]:
            problems += post["ошибки"]
        if after["events"][:len(before["events"])] != before["events"]:
            problems.append("прежние события изменены")
        if len(after["events"]) != len(before["events"]) + 1:
            problems.append("ожидалось ровно одно событие миграции")
        for t in before["rows"]:
            if before["ids"][t] != after["ids"][t]:
                problems.append(f"таблица {t}: изменился набор ID")
            elif before["rows"][t] != after["rows"][t]:
                problems.append(f"таблица {t}: изменилось содержимое прежних столбцов")
        if problems:
            raise PtoError("миграция отменена, исходная база не изменена: " + "; ".join(problems))
        bak_db, bak_log = _free(case / f"pto.v{old}.bak.db"), _free(case / f"anchors.v{old}.bak.log")
        os.replace(case / "pto.db", bak_db)
        if (case / "anchors.log").exists():
            os.replace(case / "anchors.log", bak_log)
        os.replace(work / "pto.db", case / "pto.db")
        if (work / "anchors.log").exists():
            os.replace(work / "anchors.log", case / "anchors.log")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    human_unverified = sorted(v for v in legacy["сверившие"] if v != engineer)
    return {"схема": f"{old} → {SCHEMA_VERSION}", "событий_до": len(before["events"]),
            "событий_после": len(before["events"]) + 1, "прежние_события_неизменны": True,
            "ID_сохранены": True, "записей_до": counts, "инженер": engineer,
            "резервная_копия": [bak_db.name, bak_log.name],
            "доказательства_без_происхождения": legacy["агент_или_без_запуска"],
            "доказательства_человек": legacy["человек"],
            "сверившие_без_роли_инженера": human_unverified,
            "участники_прежних_Review": history["review"], "участники_прежних_Decision": history["decision"],
            "факты_F2_и_выше_без_подтверждённого_происхождения": lacking,
            "вышли_из_раздела_1_по_происхождению": left,
            "рекомендация": ("нормативный реестр пуст или неполон: загрузите его (load-norms); основания без пункта реестра — "
                             "не выше B1" if old in (4, 5, 6) else
                             "уровни F прежних фактов сохранены как были; назначьте роли (add-role) участникам прежних "
                             "Review/Decision и сверившим, затем выполните recompute-levels — факты без запусков "
                             "читателей будут понижены до F1, затронутые замечания переоценены")}

def _from_v3(w, engineer, legacy):
    """Переход 3 → 4 внутри события миграции: первый инженер, происхождение прежних доказательств."""
    bootstrap(w, engineer)
    for tb in w.q("SELECT id FROM text_block ORDER BY id"):
        w.update("text_block", tb["id"], {"source": "agent"})
    for e in w.q("SELECT * FROM evidence ORDER BY id"):
        upd = {"source": "agent", "field_path": "", "verified_by": None}
        if e["text_block_id"]:
            tb = w.get("text_block", e["text_block_id"])
            upd["field_path"] = tb["field_path"] or "" if tb else ""
        if e["method"] == "человек":
            m = re.search(r"\[сверил: (.+?)\]", e["note"] or "")
            upd["source"], upd["verified_by"] = "human", (m.group(1).strip() if m else "")
            legacy["человек"] += 1
            legacy["сверившие"].add(upd["verified_by"])
        else:
            legacy["агент_или_без_запуска"] += 1
        upd["binding_sha"] = P.binding_sha(w, {**e, **upd})
        w.update("evidence", e["id"], upd)


def _provenance_effects(w):
    """Переход 3 → 4: какие факты понизятся при пересчёте и какие замечания уже вышли из раздела 1 02."""
    from .facts import compute_F
    from .gates import admit
    lacking = []
    for f in w.q("SELECT * FROM fact WHERE status='действует' AND F >= 2 ORDER BY id"):
        nf, _ = compute_F(w, f["value_raw"], f["value_type"], json.loads(f["evidence_json"]),
                          json.loads(f["flags_json"]), f["docversion_id"], f["field_path"])
        if nf < f["F"]:
            lacking.append(f"{f['key']}: F{f['F']} (по происхождению F{nf})")
    # допуск в 02 вычисляется по правилам P0.2.1 сразу (подтверждение цитаты требует происхождения)
    left = []
    for iss in w.q("SELECT * FROM issue WHERE status NOT IN ('объединено','снято') ORDER BY id"):
        sec, why = admit(w, iss)
        if sec != 1 and iss["klass"] in ("РАСХОЖДЕНИЕ", "НАРУШЕНИЕ", "РЕДАКЦИОННОЕ") and                 any("цитата не подтверждена" in x for x in why):
            left.append(iss["id"])
    return lacking, left
