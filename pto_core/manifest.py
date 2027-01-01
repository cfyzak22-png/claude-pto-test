"""Загрузка манифеста (JSON) в одной транзакции: либо всё, либо ничего.

Разделы (в порядке применения): subjects, vocab, documents (с versions), reader_runs (запуски читателей, P0.2.1),
text_blocks, confirmations (подтверждение блока независимым чтением, P0.2.1), evidence, basis, facts,
attach (повторные чтения фактов), approvals, approval_scope, zones, fields.
Загружать манифест может участник с ролью инженера или читателя (P0.2.1). Пути вывода читателей в reader_runs —
абсолютные или относительно base_dir (для CLI — папка манифеста)."""
from .util import PtoError
from . import facts as F, basis as B, coverage as C, provenance as P
from .intake import add_document, link_version, new_run
from .roles import require

SECTIONS = ("subjects", "vocab", "documents", "reader_runs", "text_blocks", "confirmations", "evidence", "basis",
            "facts", "attach", "approvals", "approval_scope", "zones", "fields")
# читатель вносит только чтения; толкование (факты, связи, основания, согласования, покрытие) и сверка «человек» —
# инженер
READER_SECTIONS = ("reader_runs", "text_blocks", "confirmations", "evidence")


def load(store, m, actor="загрузка", case_dir=None, label="", base_dir=None):
    unknown = [k for k in m if k not in SECTIONS and not k.startswith("_")]
    if unknown:
        raise PtoError(f"неизвестные разделы манифеста: {unknown} (допустимо: {', '.join(SECTIONS)})")
    role = require(store, actor, ("engineer", "reader"), "загрузка манифеста")
    if role == "reader":
        extra = [k for k in m if k in SECTIONS and k not in READER_SECTIONS and m[k]]
        if extra:
            raise PtoError(f"загрузка манифеста: участник с ролью читателя вносит только {', '.join(READER_SECTIONS)}; "
                           f"разделы {extra} — инженер")
        if any(e.get("method") == "человек" for e in m.get("evidence", [])):
            raise PtoError("загрузка манифеста: сверку с оригиналом (метод «человек») вносит инженер, а не читатель")
    cnt = {}
    with store.tx("manifest.load", actor):
        rid = new_run(store, "manifest", actor, {"манифест": label})
        for s in m.get("subjects", []):
            F.add_subject(store, s)
        cnt["subjects"] = len(m.get("subjects", []))
        for v in m.get("vocab", []):
            F.add_vocab(store, v)
        for d in m.get("documents", []):
            add_document(store, d)
            for v in d.get("versions", []):
                link_version(store, d["lineage_key"], v["file"], v.get("page_from"), v.get("page_to"),
                             v.get("content_fp"), rid)
        for r in m.get("reader_runs", []):
            P.register_run(store, r, actor, case_dir or store.dir, base_dir)
        for b in m.get("text_blocks", []):
            F.add_text_block(store, b)
        for c in m.get("confirmations", []):
            P.confirm(store, c, actor)
        for e in m.get("evidence", []):
            F.add_evidence(store, e, case_dir)
        for b in m.get("basis", []):
            B.add_basis(store, b)
        for f in m.get("facts", []):
            F.add_fact(store, f)
        for a in m.get("attach", []):
            F.attach_evidence(store, a["fact"], a.get("evidence", []), actor, a.get("flags_add", ()))
        for a in m.get("approvals", []):
            B.add_approval(store, a)
        for s in m.get("approval_scope", []):
            B.set_approval_scope(store, s)
        for z in m.get("zones", []):
            C.set_zone(store, z)
        for f in m.get("fields", []):
            C.set_field(store, f)
        for k in SECTIONS:
            cnt[k] = len(m.get(k, []))
    return rid, cnt
