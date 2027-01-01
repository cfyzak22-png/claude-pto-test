"""Хранилище проверки: SQLite + журнал событий только на дополнение.

Любое изменение состояния выполняется операциями insert/update внутри транзакции Store.tx(); при фиксации
операции записываются одним событием журнала. Событие содержит хеш предыдущего события (цепочка SHA-256).
Состояние таблиц полностью воспроизводимо повторным применением событий (replay).

Гарантии контроля целостности (verify_log) — описаны честно:
  ОБНАРУЖИВАЕТСЯ: изменение, удаление или вставка события без пересчёта всей последующей цепочки;
  правка таблиц состояния в обход журнала (состояние ≠ результат повторного применения событий);
  усечение журнала или его подмена, если файл якорей anchors.log сохранился и не изменён согласованно.
  НЕ ОБНАРУЖИВАЕТСЯ: согласованная перезапись журнала И файла якорей (цепочка без секретного ключа и без
  внешней отметки времени — это не электронная подпись); изменения, сделанные до первой записи якоря;
  правка файлов вне базы (вырезки, манифесты), если их SHA-256 не записан в событии."""
import json, sqlite3
from contextlib import contextmanager
from pathlib import Path
from . import SCHEMA_VERSION, VERSION
from .util import PtoError, canon, sha256_text, now

GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS event (seq INTEGER PRIMARY KEY, ts TEXT, actor TEXT, kind TEXT, payload TEXT,
    prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS meta (id TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS run (id TEXT PRIMARY KEY, kind TEXT, ts TEXT, actor TEXT, params_json TEXT, scope_json TEXT,
    result_json TEXT);
CREATE TABLE IF NOT EXISTS source (id TEXT PRIMARY KEY, rel_path TEXT UNIQUE, current_fversion TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS fversion (id TEXT PRIMARY KEY, source_id TEXT, sha256 TEXT, size INTEGER, mtime TEXT,
    run_id TEXT, supersedes TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS skipped (id TEXT PRIMARY KEY, run_id TEXT, rel_path TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS document (id TEXT PRIMARY KEY, lineage_key TEXT UNIQUE, doc_type TEXT, number_raw TEXT,
    number_norm TEXT, title TEXT, layer TEXT, current_dv TEXT);
CREATE TABLE IF NOT EXISTS docversion (id TEXT PRIMARY KEY, document_id TEXT, vno INTEGER, content_fp TEXT,
    supersedes TEXT, run_id TEXT);
CREATE TABLE IF NOT EXISTS docloc (id TEXT PRIMARY KEY, docversion_id TEXT, fversion_id TEXT, page_from INTEGER,
    page_to INTEGER, run_id TEXT);
CREATE TABLE IF NOT EXISTS subject (id TEXT PRIMARY KEY, key TEXT UNIQUE, kind TEXT, name TEXT);
CREATE TABLE IF NOT EXISTS vocab (id TEXT PRIMARY KEY, attribute TEXT, canonical TEXT, variant_raw TEXT,
    variant_norm TEXT, approved_by TEXT, approved_date TEXT);
CREATE TABLE IF NOT EXISTS text_block (id TEXT PRIMARY KEY, key TEXT UNIQUE, docversion_id TEXT, page INTEGER,
    zone TEXT, field_path TEXT, text_raw TEXT, method TEXT, F INTEGER, flags_json TEXT, source TEXT,
    reader_run_id TEXT, reader_block_id TEXT);
CREATE TABLE IF NOT EXISTS evidence (id TEXT PRIMARY KEY, key TEXT UNIQUE, docversion_id TEXT, page INTEGER, zone TEXT,
    bbox_json TEXT, quote_raw TEXT, method TEXT, crop_path TEXT, crop_sha TEXT, text_block_id TEXT,
    quote_verified TEXT, note TEXT, source TEXT, reader_run_id TEXT, reader_block_id TEXT, input_sha256 TEXT,
    field_path TEXT, verified_by TEXT, binding_sha TEXT);
CREATE TABLE IF NOT EXISTS fact (id TEXT PRIMARY KEY, key TEXT UNIQUE, docversion_id TEXT, layer TEXT,
    subject_id TEXT, link_level INTEGER, link_basis TEXT, attribute TEXT, value_type TEXT, value_raw TEXT,
    value_norm TEXT, norm_method TEXT, norm_error TEXT, unit_raw TEXT, unit_norm TEXT, qty_base TEXT, dim TEXT,
    work_type TEXT, scope TEXT, period_from TEXT, period_to TEXT, field_path TEXT, F INTEGER, flags_json TEXT,
    evidence_json TEXT, basis_id TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS fact_level (id TEXT PRIMARY KEY, fact_id TEXT, old_F INTEGER, new_F INTEGER,
    reason TEXT, evidence_json TEXT, actor TEXT);
CREATE TABLE IF NOT EXISTS basis (id TEXT PRIMARY KEY, key TEXT UNIQUE, kind TEXT, ref TEXT, title TEXT, B INTEGER,
    quote TEXT, applicability TEXT, norm_clause_id TEXT, dates_json TEXT, scope TEXT);
CREATE TABLE IF NOT EXISTS basis_edition (id TEXT PRIMARY KEY, basis_id TEXT, label TEXT, valid_from TEXT,
    valid_to TEXT, B INTEGER, quote TEXT);
CREATE TABLE IF NOT EXISTS approval (id TEXT PRIMARY KEY, key TEXT UNIQUE, docversion_id TEXT, number_raw TEXT,
    date TEXT, signatory TEXT);
CREATE TABLE IF NOT EXISTS approval_item (id TEXT PRIMARY KEY, approval_id TEXT, item_no TEXT, subject_id TEXT,
    attribute TEXT, decision TEXT, condition_text TEXT, value_raw TEXT, value_norm TEXT, in_rd TEXT);
CREATE TABLE IF NOT EXISTS approval_scope (id TEXT PRIMARY KEY, subject_id TEXT, complete INTEGER,
    confirmed_by TEXT, confirmed_date TEXT);
CREATE TABLE IF NOT EXISTS zone_cov (id TEXT PRIMARY KEY, docversion_id TEXT, page INTEGER, zone TEXT, status TEXT,
    method TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS field_cov (id TEXT PRIMARY KEY, docversion_id TEXT, field TEXT, page INTEGER, zone TEXT,
    status TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS conflict (id TEXT PRIMARY KEY, run_id TEXT, subject_id TEXT, attribute TEXT,
    groups_json TEXT);
CREATE TABLE IF NOT EXISTS xskip (id TEXT PRIMARY KEY, run_id TEXT, subject_id TEXT, attribute TEXT, fact_a TEXT,
    fact_b TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS issue (id TEXT PRIMARY KEY, anchor_key TEXT, relaxed_key TEXT, anchor_json TEXT,
    rule TEXT, kind TEXT, series_key TEXT, klass_proposed TEXT, klass TEXT, reasons_json TEXT, status TEXT,
    priority TEXT, conclusion TEXT, title TEXT, question TEXT, fix_text TEXT, fix_values_json TEXT, basis_id TEXT,
    audience TEXT, provisional INTEGER, merged_into TEXT, created_run TEXT, updated_run TEXT, last_obs TEXT,
    fact_ids_json TEXT, evidence_ids_json TEXT);
CREATE TABLE IF NOT EXISTS issue_alias (id TEXT PRIMARY KEY, issue_id TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS issue_history (id TEXT PRIMARY KEY, issue_id TEXT, run_id TEXT, field TEXT, old TEXT,
    new TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS observation (id TEXT PRIMARY KEY, issue_id TEXT, run_id TEXT, docversions_json TEXT,
    fact_ids_json TEXT, evidence_ids_json TEXT, snapshot_json TEXT, material_fp TEXT, fix_fp TEXT);
CREATE TABLE IF NOT EXISTS rejected (id TEXT PRIMARY KEY, run_id TEXT, anchor_json TEXT, reason TEXT, proposal_json TEXT);
CREATE TABLE IF NOT EXISTS review (id TEXT PRIMARY KEY, issue_id TEXT, actor TEXT, verdict TEXT, reason TEXT,
    run_id TEXT, obs_id TEXT, material_fp TEXT, fix_fp TEXT);
CREATE TABLE IF NOT EXISTS decision (id TEXT PRIMARY KEY, issue_id TEXT, actor TEXT, action TEXT, reason TEXT,
    date TEXT, obs_id TEXT, material_fp TEXT, fix_fp TEXT);
CREATE TABLE IF NOT EXISTS match_queue (id TEXT PRIMARY KEY, obs_id TEXT, provisional_issue TEXT, candidates_json TEXT,
    state TEXT, resolution TEXT);
CREATE TABLE IF NOT EXISTS role (id TEXT PRIMARY KEY, actor TEXT, role TEXT, status TEXT, assigned_by TEXT, reason TEXT,
    date TEXT);
CREATE TABLE IF NOT EXISTS reader_run (id TEXT PRIMARY KEY, key TEXT UNIQUE, tool TEXT, tool_version TEXT, method TEXT,
    channel TEXT, kind TEXT, input_fversion_id TEXT, input_sha256 TEXT, params_json TEXT, params_sha256 TEXT,
    output_path TEXT, output_sha256 TEXT, started TEXT, finished TEXT, launched_by TEXT, registered_by TEXT,
    registered_ts TEXT, native_ok INTEGER, n_blocks INTEGER);
CREATE TABLE IF NOT EXISTS reader_block (id TEXT PRIMARY KEY, run_id TEXT, idx INTEGER, page INTEGER, zone TEXT,
    field_path TEXT, text_raw TEXT, text_sha TEXT);
CREATE TABLE IF NOT EXISTS tb_confirm (id TEXT PRIMARY KEY, text_block_id TEXT, reader_run_id TEXT,
    reader_block_id TEXT, agrees INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS norm_source (id TEXT PRIMARY KEY, key TEXT UNIQUE, kind TEXT, title TEXT, file_name TEXT,
    copy_path TEXT, sha256 TEXT, pages INTEGER, added_by TEXT, note TEXT, doc_key TEXT, edition TEXT, url TEXT,
    retrieved TEXT, publisher TEXT);
CREATE TABLE IF NOT EXISTS norm_page (id TEXT PRIMARY KEY, source_id TEXT, page INTEGER, text TEXT, text_sha TEXT);
CREATE TABLE IF NOT EXISTS norm_doc (id TEXT PRIMARY KEY, key TEXT UNIQUE, kind TEXT, issuer TEXT, number TEXT, date TEXT,
    title TEXT, valid_from TEXT, valid_to TEXT, requisites_status TEXT, requisites_source TEXT, force TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS norm_amend (id TEXT PRIMARY KEY, doc_id TEXT, target_doc_id TEXT, part TEXT, clauses_json TEXT,
    effective_from TEXT);
CREATE TABLE IF NOT EXISTS norm_clause (id TEXT PRIMARY KEY, key TEXT UNIQUE, doc_id TEXT, part TEXT, no TEXT, title TEXT);
CREATE TABLE IF NOT EXISTS norm_text (id TEXT PRIMARY KEY, clause_id TEXT, label TEXT, valid_from TEXT, valid_to TEXT,
    amended_by TEXT, text TEXT, source_id TEXT, page INTEGER, status TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS norm_appl (id TEXT PRIMARY KEY, clause_id TEXT, text_id TEXT, scope_json TEXT, condition TEXT,
    confirmed_by TEXT, date TEXT, reason TEXT, status TEXT, basis_type TEXT, basis_ref TEXT);
CREATE TABLE IF NOT EXISTS norm_unc (id TEXT PRIMARY KEY, ref TEXT, kind TEXT, note TEXT, source TEXT, status TEXT,
    date TEXT);
CREATE TABLE IF NOT EXISTS mx_profile (id TEXT PRIMARY KEY, key TEXT UNIQUE, version TEXT, title TEXT, sha TEXT,
    file_sha TEXT, json TEXT);
CREATE TABLE IF NOT EXISTS mx_target (id TEXT PRIMARY KEY, key TEXT UNIQUE, name TEXT, kind TEXT, work_type TEXT,
    type_basis TEXT, source_kind TEXT, source_ref TEXT, fact_key TEXT, actor TEXT, role TEXT);
CREATE TABLE IF NOT EXISTS mx_attr (id TEXT PRIMARY KEY, target TEXT, attr TEXT, value TEXT, source_kind TEXT,
    source_ref TEXT, fact_key TEXT, actor TEXT, role TEXT, date TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS mx_source (id TEXT PRIMARY KEY, key TEXT UNIQUE, kind TEXT, ref TEXT, lineage_key TEXT,
    approved_by TEXT, approved_date TEXT, complete INTEGER, items_json TEXT, actor TEXT);
CREATE TABLE IF NOT EXISTS mx_presence (id TEXT PRIMARY KEY, row_key TEXT, status TEXT, lineage_key TEXT, link_basis TEXT,
    ref TEXT, reason TEXT, actor TEXT, date TEXT, status_rec TEXT);
CREATE TABLE IF NOT EXISTS mx_decision (id TEXT PRIMARY KEY, row_key TEXT, decision TEXT, basis_type TEXT, basis_ref TEXT,
    reason TEXT, actor TEXT, date TEXT, fp TEXT, status TEXT);
"""
# столбцы, добавленные к существующим таблицам (в конце таблицы — для миграции ALTER TABLE ADD COLUMN):
# схема 4 (P0.2.1) — происхождение; схема 5 (P0.2.2) — связь основания с пунктом нормативного реестра.
# Новые таблицы создаются при миграции из SCHEMA (CREATE TABLE IF NOT EXISTS); схема 7 (P0.2.3) — только новые
# таблицы матрицы комплектности mx_*.
ADDED_COLUMNS = {
    4: {"text_block": ("source", "reader_run_id", "reader_block_id"),
        "evidence": ("source", "reader_run_id", "reader_block_id", "input_sha256", "field_path", "verified_by",
                     "binding_sha")},
    5: {"basis": ("norm_clause_id", "dates_json", "scope")},
    6: {"norm_source": ("doc_key", "edition", "url", "retrieved", "publisher"),
        "norm_appl": ("basis_type", "basis_ref")},
}

STATE_TABLES = [ln.split()[5] for ln in SCHEMA.splitlines() if ln.startswith("CREATE TABLE") and " event " not in ln]


class Store:
    def __init__(self, case_dir):
        self.dir = Path(case_dir)
        self.path = self.dir / "pto.db"
        self.anchors = self.dir / "anchors.log"
        self.con = None
        self._ops = None
        self._kind = None

    # ---- открытие ----
    @classmethod
    def create(cls, case_dir, meta, engineer=None, roles=()):
        """Новая проверка. engineer — первый инженер (роль назначается событием case.init); без него ни одна
        операция, требующая роли, выполнена не будет. roles — [(участник, роль)], назначаемые этим инженером
        в том же событии."""
        from .roles import bootstrap, assign
        s = cls(case_dir)
        if s.path.exists():
            raise PtoError(f"проверка уже создана: {s.path}")
        s.dir.mkdir(parents=True, exist_ok=True)
        s._connect()
        with s.tx("case.init", "система"):
            for k, v in {"schema_version": SCHEMA_VERSION, "core_version": VERSION, **meta}.items():
                s.insert("meta", {"id": k, "value": str(v)})
            if engineer:
                bootstrap(s, engineer)
                for who, role in roles:
                    assign(s, engineer, who, role, "назначено при создании проверки")
        return s

    @classmethod
    def open(cls, case_dir, any_schema=False):
        """Открыть проверку. База другой версии схемы не изменяется (таблицы не создаются) — отказ с подсказкой."""
        s = cls(case_dir)
        if not s.path.exists():
            raise PtoError(f"проверка не найдена: {s.path} (создайте командой init-case)")
        s.con = sqlite3.connect(str(s.path), isolation_level=None)
        s.con.row_factory = sqlite3.Row
        try:
            sv = s.meta("schema_version")
        except sqlite3.Error:
            sv = None
        if any_schema:
            return s
        if sv != str(SCHEMA_VERSION):
            s.close()
            hint = " — выполните migrate-schema" if sv in ("3", "4", "5", "6") else ""
            raise PtoError(f"версия схемы базы {sv} не поддерживается (ожидается {SCHEMA_VERSION}){hint}")
        s.con.executescript(SCHEMA)
        return s

    def _connect(self):
        self.con = sqlite3.connect(str(self.path), isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        self.con.commit()

    def close(self):
        if self.con:
            self.con.close()
            self.con = None

    # ---- чтение ----
    def q(self, sql, params=()):
        return [dict(r) for r in self.con.execute(sql, params).fetchall()]

    def one(self, sql, params=()):
        r = self.con.execute(sql, params).fetchone()
        return dict(r) if r else None

    def get(self, table, id_):
        return self.one(f"SELECT * FROM {table} WHERE id=?", (id_,))

    def meta(self, key, default=None):
        r = self.one("SELECT value FROM meta WHERE id=?", (key,))
        return r["value"] if r else default

    # ---- запись ----
    @contextmanager
    def tx(self, kind, actor):
        if self._ops is not None:
            raise PtoError("вложенная транзакция")
        self._ops, self._kind, self._actor = [], kind, actor
        try:
            self.con.execute("BEGIN")
            yield self
            if self._ops:
                self._write_event()
            self.con.commit()
            if self._ops:
                self._write_anchor()
        except BaseException:
            self.con.rollback()
            raise
        finally:
            self._ops = None

    def _need_tx(self):
        if self._ops is None:
            raise PtoError("изменение вне транзакции")

    def insert(self, table, row):
        self._need_tx()
        op = {"op": "insert", "table": table, "row": row}
        _apply(self.con, op)
        self._ops.append(op)
        return row

    def update(self, table, id_, fields):
        self._need_tx()
        if not fields:
            return
        op = {"op": "update", "table": table, "id": id_, "fields": fields}
        _apply(self.con, op)
        self._ops.append(op)

    def next_id(self, counter, prefix, width=4):
        """Монотонный счётчик в meta: номера никогда не переиспользуются."""
        cur = int(self.meta("ctr:" + counter, "0"))
        n = cur + 1
        if cur == 0:
            self.insert("meta", {"id": "ctr:" + counter, "value": str(n)})
        else:
            self.update("meta", "ctr:" + counter, {"value": str(n)})
        return f"{prefix}{n:0{width}d}"

    def _write_event(self):
        last = self.one("SELECT seq, hash FROM event ORDER BY seq DESC LIMIT 1")
        seq = (last["seq"] + 1) if last else 1
        prev = last["hash"] if last else GENESIS
        ts = now()
        payload = canon({"ops": self._ops})
        h = sha256_text(canon([seq, ts, self._actor, self._kind, payload, prev]))
        self.con.execute("INSERT INTO event (seq, ts, actor, kind, payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                         (seq, ts, self._actor, self._kind, payload, prev, h))
        self._last = (seq, h)

    def _write_anchor(self):
        seq, h = self._last
        with open(self.anchors, "a", encoding="utf-8") as f:
            f.write(f"{seq} {h}\n")

    # ---- проверка целостности ----
    def verify_log(self):
        res = {"событий": 0, "цепочка_цела": True, "состояние_совпадает_с_журналом": True,
               "якоря_совпадают": True, "ошибки": []}
        prev = GENESIS
        events = self.q("SELECT * FROM event ORDER BY seq")
        res["событий"] = len(events)
        expect_seq = 1
        for e in events:
            if e["seq"] != expect_seq:
                res["цепочка_цела"] = False
                res["ошибки"].append(f"пропуск или перестановка номера события: ожидалось {expect_seq}, найдено {e['seq']}")
                expect_seq = e["seq"]
            h = sha256_text(canon([e["seq"], e["ts"], e["actor"], e["kind"], e["payload"], prev]))
            if e["prev_hash"] != prev or e["hash"] != h:
                res["цепочка_цела"] = False
                res["ошибки"].append(f"событие {e['seq']}: хеш не совпадает (изменено, удалено или вставлено)")
            prev = e["hash"]
            expect_seq += 1
        # повторное применение событий в пустую базу и сравнение состояния
        mem = sqlite3.connect(":memory:")
        mem.row_factory = sqlite3.Row
        mem.executescript(SCHEMA)
        try:
            for e in events:
                for op in json.loads(e["payload"])["ops"]:
                    _apply(mem, op)
        except Exception as ex:  # повреждённое событие
            res["состояние_совпадает_с_журналом"] = False
            res["ошибки"].append(f"повторное применение журнала невозможно: {ex}")
        else:
            have = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for t in STATE_TABLES:
                # сравнение по столбцам этой базы (у базы схемы 3 до миграции их меньше); отсутствующая таблица — пустая
                if t in have:
                    cols = [r[1] for r in self.con.execute(f"PRAGMA table_info({t})")]
                    sel = ",".join(cols)
                    a = [tuple(r) for r in self.con.execute(f"SELECT {sel} FROM {t} ORDER BY id").fetchall()]
                    b = [tuple(r) for r in mem.execute(f"SELECT {sel} FROM {t} ORDER BY id").fetchall()]
                else:
                    a, b = [], [tuple(r) for r in mem.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()]
                if a != b:
                    res["состояние_совпадает_с_журналом"] = False
                    res["ошибки"].append(f"таблица {t}: состояние не совпадает с журналом (правка в обход журнала)")
        mem.close()
        # якоря
        if not self.anchors.exists():
            res["якоря_совпадают"] = False
            res["ошибки"].append("файл anchors.log отсутствует")
        else:
            by_seq = {e["seq"]: e["hash"] for e in events}
            lines = [ln.split() for ln in self.anchors.read_text(encoding="utf-8").splitlines() if ln.strip()]
            for parts in lines:
                if len(parts) != 2 or not parts[0].isdigit():
                    res["якоря_совпадают"] = False
                    res["ошибки"].append(f"повреждённая строка якоря: {' '.join(parts)}")
                    continue
                s, h = int(parts[0]), parts[1]
                if by_seq.get(s) != h:
                    res["якоря_совпадают"] = False
                    res["ошибки"].append(f"якорь события {s} не совпадает с журналом (усечение или подмена)")
            if lines and events and int(lines[-1][0]) != events[-1]["seq"]:
                res["якоря_совпадают"] = False
                res["ошибки"].append("последний якорь не соответствует последнему событию журнала")
        res["целостность_подтверждена"] = not res["ошибки"]
        res["гарантии"] = ("обнаруживаются: правка/удаление/вставка событий без пересчёта цепочки, правка таблиц "
                           "в обход журнала, усечение или подмена журнала при сохранном anchors.log; "
                           "не обнаруживается: согласованная перезапись журнала и anchors.log (нет секретного ключа)")
        return res


def _apply(con, op):
    t = op["table"]
    if t not in STATE_TABLES:
        raise PtoError(f"неизвестная таблица {t}")
    if op["op"] == "insert":
        row = op["row"]
        cols = list(row)
        con.execute(f"INSERT INTO {t} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                    [row[c] for c in cols])
    elif op["op"] == "update":
        f = op["fields"]
        cols = list(f)
        cur = con.execute(f"UPDATE {t} SET {','.join(c + '=?' for c in cols)} WHERE id=?", [f[c] for c in cols] + [op["id"]])
        if cur.rowcount != 1:
            raise PtoError(f"обновление {t}/{op['id']}: запись не найдена")
    else:
        raise PtoError(f"неизвестная операция {op['op']}")
