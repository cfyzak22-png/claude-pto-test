"""Командная строка pto-core. Коды выхода: 0 — выполнено; 1 — проверка выполнена и выявила нарушение
(целостность журнала, неизменность исходников, происхождение данных); 2 — ошибка запуска или данных (ничего не
записано). --actor — ЗАЯВЛЕННОЕ имя участника: роли проверяются ядром, но это не аутентификация (P0.2.1)."""
import argparse, json, sys
from pathlib import Path
from . import VERSION
from .util import PtoError, InputGuard, check_separate, read_json, today
from .store import Store
from . import intake as I, manifest as M, findings as FI, crosscheck as X, rules as R, export as E, scoring as S
from . import roles as RL, provenance as P, migrate as MG, norms as N, matrix as MX


def _out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def _guarded(paths, fn):
    g = InputGuard(paths)
    res = fn()
    bad = g.changed()
    if bad:
        raise PtoError(f"входные файлы изменились во время работы: {bad}")
    return res


def _items(path):
    data = read_json(path)
    return data if isinstance(data, list) else [data]


def cmd_init(a):
    check_separate(a.case, a.object_root)
    if not Path(a.object_root).is_dir():
        raise PtoError(f"исходная папка не найдена: {a.object_root}")
    if not a.prefix or not all(c.isalnum() or c == "-" for c in a.prefix):
        raise PtoError("префикс ID: буквы, цифры и дефис")
    eng = (a.engineer or a.actor or "").strip()
    s = Store.create(a.case, {"object_root": str(Path(a.object_root).resolve()), "prefix": a.prefix,
                              "name": a.name or a.prefix}, engineer=eng,
                     roles=[tuple(x.split("=", 1)[::-1]) for x in a.role])
    s.close()
    return {"проверка": str(Path(a.case).resolve()), "префикс": a.prefix, "инженер": eng}


def _with_store(a, fn):
    s = Store.open(a.case)
    try:
        check_separate(a.case, s.meta("object_root"))
        return fn(s)
    finally:
        s.close()


def cmd_intake(a):
    return _with_store(a, lambda s: dict(zip(("прогон", "итог"), I.intake(s, a.actor))))


def cmd_load(a):
    def f(s):
        return _guarded([a.manifest], lambda: dict(zip(("прогон", "загружено"),
                                                       M.load(s, read_json(a.manifest), a.actor, a.case, str(a.manifest),
                                                              Path(a.manifest).resolve().parent))))
    return _with_store(a, f)


def _section_loader(section):
    def cmd(a):
        def f(s):
            return _guarded([a.json], lambda: dict(zip(("прогон", "загружено"),
                                                       M.load(s, {section: _items(a.json)}, a.actor, a.case, str(a.json),
                                                              Path(a.json).resolve().parent))))
        return _with_store(a, f)
    return cmd


def cmd_link(a):
    def f(s):
        pf, pt = (None, None)
        if a.pages:
            x, _, y = a.pages.partition("-")
            pf, pt = int(x), int(y or x)
        RL.require(s, a.actor, ("engineer",), "привязка версии документа")
        with s.tx("link-version", a.actor):
            rid = I.new_run(s, "link-version", a.actor, {"doc": a.doc, "file": a.file})
            dv, changed = I.link_version(s, a.doc, a.file, pf, pt, a.content_fp, rid)
        return {"версия_документа": dv, "новая_версия": changed}
    return _with_store(a, f)


def cmd_propose(a):
    return _with_store(a, lambda s: _guarded([a.json], lambda: dict(zip(("прогон", "итог"),
                                                                         FI.submit_agent_proposals(s, _items(a.json), a.actor)))))


def cmd_crosscheck(a):
    def f(s):
        rid, props, summ = X.run(s, a.actor)
        res = FI.process(s, rid, props, X.scope_for(s, X.RULES), a.actor)
        return {"прогон": rid, "сводка": summ, "замечания": res}
    return _with_store(a, f)


def cmd_rules(a):
    def f(s):
        rid, props, summ = R.run(s, a.actor, a.exceptions)
        res = FI.process(s, rid, props, X.scope_for(s, R.RULE_CODES), a.actor)
        return {"прогон": rid, "сводка": summ, "замечания": res}
    return _with_store(a, f)


def cmd_review(a):
    return _with_store(a, lambda s: dict(zip(("замечание", "класс"), FI.review(s, a.issue, a.actor, a.verdict, a.reason))))


def cmd_decide(a):
    return _with_store(a, lambda s: dict(zip(("замечание", "класс"),
                                             FI.decide(s, a.issue, a.actor, a.action, a.reason, a.date or today()))))


def cmd_match(a):
    def f(s):
        if not a.queue:
            return {"очередь": FI.queue(s)}
        return {"результат": FI.resolve_queue(s, a.queue, a.action, a.actor, a.reason, a.target)}
    return _with_store(a, f)


def cmd_merge(a):
    return _with_store(a, lambda s: {"оставлено": FI.merge(s, a.keep, a.absorb, a.actor, a.reason)})


def cmd_split(a):
    return _with_store(a, lambda s: {"новое": FI.split(s, a.issue, a.obs, a.actor, a.reason)})


def cmd_export(a):
    def f(s):
        out, data = E.export(s, a.out)
        n = len(data["замечания"])
        return {"папка": str(out), "замечаний": n,
                "в_02_р1": sum(1 for i in data["замечания"] if i["раздел_02"] == 1),
                "в_02_р2": sum(1 for i in data["замечания"] if i["раздел_02"] == 2)}
    return _with_store(a, f)


def cmd_score(a):
    paths = [p for p in [a.export, a.gold] + (a.repeat or []) + (a.ids or []) if p]
    def f():
        if a.repeat:
            return S.repeatability([S.load(p) for p in a.repeat])
        if a.ids:
            return S.id_stability(S.load(a.ids[0]), S.load(a.ids[1]))
        if not (a.export and a.gold):
            raise PtoError("score: нужны --export и --gold, либо --repeat, либо --ids")
        return S.score(S.load(a.export), S.load(a.gold))
    res = _guarded(paths, f)
    if a.out:
        from .util import write_json
        write_json(a.out, res)
    return res


def cmd_verify_imm(a):
    res = _with_store(a, I.verify_immutability)
    return res, (0 if res["исходники_не_изменены"] else 1)


def cmd_verify_log(a):
    res = _with_store(a, lambda s: s.verify_log())
    return res, (0 if res["целостность_подтверждена"] else 1)


def cmd_add_role(a):
    def f(s):
        with s.tx("role.assign", a.actor):
            rid = RL.assign(s, a.actor, a.who, a.role, a.reason)
        return {"назначение": rid, "участник": a.who, "роль": a.role,
                "примечание": "роль — не аутентификация: ядро проверяет заявленное имя участника"}
    return _with_store(a, f)


def cmd_revoke_role(a):
    def f(s):
        with s.tx("role.revoke", a.actor):
            rid = RL.revoke(s, a.actor, a.who, a.reason)
        return {"отозвано": rid, "участник": a.who}
    return _with_store(a, f)


def cmd_roles(a):
    return _with_store(a, lambda s: {"роли": RL.listing(s)})


def cmd_register_reader(a):
    return _section_loader("reader_runs")(a)


def cmd_verify_prov(a):
    res = _with_store(a, P.verify)
    return res, (0 if res["происхождение_подтверждено"] else 1)


def cmd_recompute(a):
    return _with_store(a, lambda s: FI.recompute_levels(s, a.actor))


def cmd_migrate(a):
    if not (a.engineer or "").strip():
        raise PtoError("migrate-schema: укажите --engineer (первый инженер проверки в схеме 4)")
    return MG.migrate(a.case, a.engineer.strip())


def cmd_norm_source(a):
    def f(s):
        with s.tx("norm.source", a.actor):
            sid = N.add_source(s, {"key": a.key, "file": a.file, "kind": a.kind, "title": a.title, "note": a.note},
                               a.actor, a.case)
        return {"источник": sid, "ключ": a.key}
    return _with_store(a, lambda s: _guarded([a.file], lambda: f(s)))


def cmd_load_norms(a):
    def f(s):
        with s.tx("norm.registry", a.actor):
            return {"загружено": N.load_registry(s, read_json(a.registry), a.actor)}
    return _with_store(a, lambda s: _guarded([a.registry], lambda: f(s)))


def cmd_set_norm_text(a):
    def f(s):
        with s.tx("norm.text", a.actor):
            return {"статус": N.set_text(s, {"doc": a.doc, "part": a.part, "no": a.no, "label": a.label,
                                             "text": a.text, "source": a.source, "page": a.page}, a.actor)}
    return _with_store(a, f)


def cmd_norm_level(a):
    return _with_store(a, lambda s: N.clause_level(s, N.clause_id(s, a.doc, a.part, a.no), a.date or [], a.scope))


def cmd_confirm_appl(a):
    def f(s):
        with s.tx("norm.applicability", a.actor):
            aid = N.confirm_applicability(s, {"doc": a.doc, "part": a.part, "no": a.no, "dates": a.date or [],
                                              "scope": a.scope, "condition": a.condition, "reason": a.reason}, a.actor)
        return {"применимость": aid}
    return _with_store(a, f)


def cmd_norms_report(a):
    return _with_store(a, N.report)


def cmd_verify_norm_sources(a):
    res = _with_store(a, N.verify_sources)
    return res, (0 if res["источники_не_изменены"] else 1)


def cmd_mx_profile(a):
    def f(s):
        from .util import sha256_file
        with s.tx("matrix.profile", a.actor):
            return {"профиль": MX.load_profile(s, read_json(a.file), a.actor, sha256_file(a.file))}
    return _with_store(a, lambda s: _guarded([a.file], lambda: f(s)))


def cmd_mx_load(a):
    def f(s):
        with s.tx("matrix.load", a.actor):
            return {"загружено": MX.load(s, read_json(a.manifest), a.actor)}
    return _with_store(a, lambda s: _guarded([a.manifest], lambda: f(s)))


def cmd_mx_approve(a):
    def f(s):
        with s.tx("matrix.approve", a.actor):
            return MX.approve_profile(s, {"profile": a.profile, "reason": a.reason}, a.actor)
    return _with_store(a, f)


def cmd_mx_decide(a):
    def f(s):
        with s.tx("matrix.decide", a.actor):
            return {"решение": MX.decide_row(s, {"row": a.row, "decision": a.decision, "basis_type": a.basis_type,
                                                 "basis_ref": a.basis_ref, "basis_doc": a.basis_doc,
                                                 "basis_clause": a.basis_clause, "basis_quote": a.basis_quote,
                                                 "basis_applies_to": a.basis_applies_to,
                                                 "basis_condition": a.basis_condition, "basis_page": a.basis_page,
                                                 "reason": a.reason}, a.actor)}
    return _with_store(a, f)


def cmd_mx_presence(a):
    def f(s):
        with s.tx("matrix.presence", a.actor):
            return {"запись": MX.set_presence(s, {"row": a.row, "status": a.status, "lineage_key": a.doc,
                                                  "link_basis": a.link_basis, "ref": a.ref, "reason": a.reason}, a.actor)}
    return _with_store(a, f)


def cmd_mx_matrix(a):
    def f(s):
        m = MX.build(s)
        files = MX.export(m, a.out) if a.out else {}
        return {"сводка": m["сводка"], "файлы": files}
    return _with_store(a, f)


def cmd_mx_run(a):
    def f(s):
        rid, props = MX.run(s, a.actor)
        return {"прогон": rid, "итог": FI.process(s, rid, props, {"rules": [MX.RULE], "lineages": []}, a.actor)}
    return _with_store(a, f)


def cmd_status(a):
    def f(s):
        q = lambda sql: s.one(sql)["n"]
        return {"версия_ядра": VERSION, "схема": s.meta("schema_version"), "событий": q("SELECT COUNT(*) n FROM event"),
                "ролей": q("SELECT COUNT(*) n FROM role WHERE status='действует'"),
                "запусков_читателей": q("SELECT COUNT(*) n FROM reader_run"),
                "файлов": q("SELECT COUNT(*) n FROM source"), "документов": q("SELECT COUNT(*) n FROM document"),
                "фактов": q("SELECT COUNT(*) n FROM fact"), "замечаний": q("SELECT COUNT(*) n FROM issue"),
                "очередь": q("SELECT COUNT(*) n FROM match_queue WHERE state='ожидает'")}
    return _with_store(a, f)


def build_parser():
    ap = argparse.ArgumentParser(prog="pto-core", description=f"Claude ПТО {VERSION}: ядро реестра (этап P0.2.3)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *args, case=True):
        p = sub.add_parser(name)
        if case:
            p.add_argument("--case", required=True, help="папка проверки (вне исходной папки)")
        p.add_argument("--actor", default="инженер")
        for spec in args:
            p.add_argument(*spec[0], **spec[1])
        p.set_defaults(fn=fn)
        return p

    add("init-case", cmd_init, (["--object-root"], {"required": True}), (["--prefix"], {"required": True}),
        (["--name"], {"default": ""}), (["--engineer"], {"default": ""}),
        (["--role"], {"action": "append", "default": [], "help": "роль=участник (например critic=Петров), повторяемо"}))
    add("add-role", cmd_add_role, (["--who"], {"required": True}),
        (["--role"], {"required": True, "choices": RL.ROLES}), (["--reason"], {"required": True}))
    add("revoke-role", cmd_revoke_role, (["--who"], {"required": True}), (["--reason"], {"required": True}))
    add("roles", cmd_roles)
    add("register-reader", cmd_register_reader, (["--json"], {"required": True}))
    add("verify-provenance", cmd_verify_prov)
    add("recompute-levels", cmd_recompute)
    add("migrate-schema", cmd_migrate, (["--engineer"], {"required": True}))
    clause = ((["--doc"], {"required": True}), (["--part"], {"default": ""}), (["--no"], {"required": True}))
    add("add-norm-source", cmd_norm_source, (["--key"], {"required": True}), (["--file"], {"required": True}),
        (["--kind"], {"required": True, "choices": N.SOURCE_KINDS}), (["--title"], {"default": ""}),
        (["--note"], {"default": ""}))
    add("load-norms", cmd_load_norms, (["--registry"], {"required": True}))
    add("set-norm-text", cmd_set_norm_text, *clause, (["--label"], {"required": True}), (["--text"], {"required": True}),
        (["--source"], {"required": True}), (["--page"], {"required": True, "type": int}))
    add("norm-level", cmd_norm_level, *clause, (["--date"], {"action": "append"}), (["--scope"], {"default": ""}))
    add("confirm-applicability", cmd_confirm_appl, *clause, (["--date"], {"action": "append"}),
        (["--scope"], {"action": "append", "required": True}), (["--condition"], {"required": True}),
        (["--reason"], {"required": True}))
    add("norms-report", cmd_norms_report)
    add("verify-norm-sources", cmd_verify_norm_sources)
    add("mx-profile", cmd_mx_profile, (["--file"], {"required": True}))
    add("mx-load", cmd_mx_load, (["--manifest"], {"required": True}))
    add("mx-approve", cmd_mx_approve, (["--profile"], {"default": None}), (["--reason"], {"required": True}))
    add("mx-decide", cmd_mx_decide, (["--row"], {"required": True}),
        (["--decision"], {"required": True, "choices": ("требуется", "не_требуется")}),
        (["--basis-type"], {"default": "", "choices": ("",) + MX.BASIS_TYPES}), (["--basis-ref"], {"default": ""}),
        (["--basis-doc"], {"default": ""}), (["--basis-clause"], {"default": ""}),
        (["--basis-quote"], {"default": ""}), (["--basis-applies-to"], {"default": ""}),
        (["--basis-condition"], {"default": ""}), (["--basis-page"], {"default": ""}),
        (["--reason"], {"required": True}))
    add("mx-presence", cmd_mx_presence, (["--row"], {"required": True}),
        (["--status"], {"required": True, "choices": ("предоставлен", "подтверждено_отсутствие")}),
        (["--doc"], {"default": ""}), (["--link-basis"], {"default": "инженер"}), (["--ref"], {"default": ""}),
        (["--reason"], {"default": ""}))
    add("mx-matrix", cmd_mx_matrix, (["--out"], {"default": None}))
    add("mx-run", cmd_mx_run)
    add("intake", cmd_intake)
    add("load", cmd_load, (["--manifest"], {"required": True}))
    for name, sec in (("add-fact", "facts"), ("add-evidence", "evidence"), ("add-basis", "basis"),
                      ("add-approval", "approvals"), ("add-text", "text_blocks")):
        add(name, _section_loader(sec), (["--json"], {"required": True}))
    add("link-version", cmd_link, (["--doc"], {"required": True}), (["--file"], {"required": True}),
        (["--pages"], {"default": ""}), (["--content-fp"], {"default": None}))
    add("propose-issue", cmd_propose, (["--json"], {"required": True}))
    add("crosscheck", cmd_crosscheck)
    add("run-rules", cmd_rules, (["--exceptions"], {"default": None}))
    add("review", cmd_review, (["--issue"], {"required": True}), (["--verdict"], {"required": True}),
        (["--reason"], {"required": True}))
    add("decide", cmd_decide, (["--issue"], {"required": True}), (["--action"], {"required": True}),
        (["--reason"], {"required": True}), (["--date"], {"default": ""}))
    add("match", cmd_match, (["--queue"], {"default": None}), (["--action"], {"default": None}),
        (["--target"], {"default": None}), (["--reason"], {"default": ""}))
    add("merge", cmd_merge, (["--keep"], {"required": True}), (["--absorb"], {"required": True}),
        (["--reason"], {"required": True}))
    add("split", cmd_split, (["--issue"], {"required": True}), (["--obs"], {"nargs": "+", "required": True}),
        (["--reason"], {"required": True}))
    add("export", cmd_export, (["--out"], {"required": True}))
    add("score", cmd_score, (["--export"], {"default": None}), (["--gold"], {"default": None}),
        (["--repeat"], {"nargs": "+"}), (["--ids"], {"nargs": 2}), (["--out"], {"default": None}), case=False)
    add("verify-immutability", cmd_verify_imm)
    add("verify-log", cmd_verify_log)
    add("status", cmd_status)
    return ap


def main(argv=None):
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    a = build_parser().parse_args(argv)
    try:
        res = a.fn(a)
    except PtoError as e:
        print("ОШИБКА: " + str(e), file=sys.stderr)
        return e.code
    code = 0
    if isinstance(res, tuple):
        res, code = res
    _out(res)
    return code
