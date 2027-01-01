#!/usr/bin/env python3
"""P0.2.4: прогон матрицы на копии реального комплекта ЭОМ и построчное сравнение с ЗАФИКСИРОВАННЫМ эталоном.

    py -I -B tools/pilot_p024.py run --frozen etalon/p0.2.4/frozen/measurable_v0.3.json \\
        --pilot C:\\PTO-AI\\PTO_PILOT_1.3.5 --input etalon/p0.2.4/pilot_input_v0.3.json --out test_results/p0.2.4/pilot

Запуск возможен ТОЛЬКО после фиксации (tools/etalon_freeze.py): проверяются манифест фиксации, SHA-256 зафиксированной
части и SHA-256 исходных файлов пилота. Оригиналы только читаются — копируются во временную папку объекта.

Ограничение этапа: матрица работает с ПОДГОТОВЛЕННЫМИ данными (pilot_input: опись логических документов, работы и
материалы по АОСР, связи «по названию» от агента). Самостоятельное чтение исходных документов — P1. Поэтому позиции
эталона об опознании документов и фактах (Ф:, Д:, И:) здесь не измеряются — они входят во вход.

Категории оценки по позициям ИЗМЕРЯЕМЫЕ:
  верно — состояние системы совпадает с ожиданием эталона;
  пропуск — эталон ожидает строку/связь, система её не дала;
  ложное_замечание — замечание или строка, которых по эталону быть не должно;
  неподтверждённый_вывод — система утверждает сильнее, чем позволяют данные (связь засчитана без подтверждения,
    «требуется» с высокой уверенностью при нерешённых вопросах);
  не_измеряется — позиция относится к входным данным (чтение документов — P1)."""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENG, AGENT = "инженер-пилот", "агент"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def gate(frozen):
    """-> (зафиксированная часть, манифест) или PtoError-подобный отказ (SystemExit)."""
    frozen = Path(frozen)
    man = frozen.with_name(frozen.name.replace(".json", ".sha256.json"))
    if not frozen.is_file() or not man.is_file():
        raise SystemExit("эталон не зафиксирован: нет файла фиксации или манифеста — сначала независимая рецензия, "
                         "утверждение инженером и tools/etalon_freeze.py")
    m = json.loads(man.read_text(encoding="utf-8"))
    if m.get("sha256_файла") != sha(frozen):
        raise SystemExit("зафиксированный файл изменён после фиксации (SHA-256 не совпадает с манифестом)")
    if not m.get("рецензия_sha256") or not m.get("утвердил"):
        raise SystemExit("манифест фиксации без рецензии и утверждения — прогон запрещён")
    return json.loads(frozen.read_text(encoding="utf-8")), m


def cli(*args):
    p = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "pto-core.py"), *map(str, args)], capture_output=True,
                       encoding="utf-8", errors="replace",
                       env={"PYTHONIOENCODING": "utf-8", "SYSTEMROOT": os.environ.get("SYSTEMROOT", "C:\\Windows")})
    return p.returncode, p.stdout, p.stderr


def must(*args):
    rc, out, err = cli(*args)
    if rc != 0:
        raise SystemExit(f"{args[0]}: {err or out}")
    return out


def run(frozen, pilot, inp, out):
    part, man = gate(frozen)
    pilot, out = Path(pilot), Path(out)
    data = json.loads(Path(inp).read_text(encoding="utf-8"))
    files = sorted({d["file"] for d in data["documents"]})
    want = {s["файл"]: s["sha256"] for s in part["источники"] if s.get("sha256")}
    for f in files:
        if f in want and sha(pilot / f) != want[f]:
            raise SystemExit(f"исходный файл пилота изменён: {f} (SHA-256 не совпадает с зафиксированным эталоном)")
    tmp = Path(tempfile.mkdtemp(prefix="pto14_pilot024_"))
    log = {"отклонённые_связи": [], "принятые_связи": [], "ошибки": []}
    try:
        obj, case = tmp / "объект", tmp / "проверка"
        for f in files:
            (obj / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pilot / f, obj / f)
        must("init-case", "--case", case, "--object-root", obj, "--prefix", "ЭОМ", "--engineer", ENG, "--role", f"agent={AGENT}")
        must("intake", "--case", case, "--actor", ENG)
        docs = {"documents": [{"lineage_key": d["lineage_key"], "doc_type": d["doc_type"], "layer": d["layer"],
                               "number_raw": d["number_raw"],
                               "versions": [{"file": d["file"], "page_from": d["pages"][0], "page_to": d["pages"][1],
                                             "content_fp": f"sha:{sha(obj / d['file'])}:{d['pages'][0]}-{d['pages'][1]}"}]}
                              for d in data["documents"]]}
        (tmp / "docs.json").write_text(json.dumps(docs, ensure_ascii=False), encoding="utf-8")
        must("load", "--case", case, "--actor", ENG, "--manifest", tmp / "docs.json")
        p = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools" / "load_norm_base.py"), "--case", str(case),
                            "--actor", ENG], capture_output=True, encoding="utf-8", errors="replace")
        if p.returncode:
            raise SystemExit("нормативная база: " + p.stderr)
        must("mx-profile", "--case", case, "--actor", ENG, "--file", ROOT / "profiles" / "requirements" / "eom_kl_out_1kv.json")
        (tmp / "obj.json").write_text(json.dumps({"targets": data["targets"], "attrs": data["attrs"]}, ensure_ascii=False),
                                      encoding="utf-8")
        must("mx-load", "--case", case, "--actor", AGENT, "--manifest", tmp / "obj.json")
        if data.get("утверждать_профиль"):
            must("mx-approve", "--case", case, "--actor", ENG, "--reason", "утверждение профиля для прогона пилота")
        for kind in ("presence_candidates", "negative_candidates"):
            for c in data[kind]:
                rc, so, se = cli("mx-presence", "--case", case, "--actor", AGENT, "--row", c["row"], "--status",
                                 "предоставлен", "--doc", c["lineage_key"], "--link-basis", "название")
                rec = {**c, "кандидат": kind, "ответ": (se or so).strip()[-300:]}
                (log["принятые_связи"] if rc == 0 else log["отклонённые_связи"]).append(rec)
        must("mx-run", "--case", case, "--actor", ENG)
        out.mkdir(parents=True, exist_ok=True)
        must("mx-matrix", "--case", case, "--actor", ENG, "--out", out)
        sys.path.insert(0, str(ROOT))
        from pto_core.store import Store
        from pto_core import matrix as MX
        s = Store.open(case)
        m = MX.build(s)
        issues = [{"row": json.loads(i["anchor_json"])["field"], "klass": i["klass"], "status": i["status"],
                   "title": i["title"]} for i in s.q("SELECT * FROM issue WHERE rule=?", (MX.RULE,))]
        s.close()
        res = score(part, m, issues, log)
        res["вход"] = {"файл": Path(inp).name, "sha256": sha(inp), "профиль_утверждён": bool(data.get("утверждать_профиль"))}
        res["эталон"] = {"зафиксированная_часть": Path(frozen).name, "sha256_содержимого": man["sha256_содержимого"]}
        (out / "pilot_score.json").write_text(json.dumps({**res, "журнал_связей": log, "замечания": issues},
                                                         ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "pilot_score.md").write_text(render(res), encoding="utf-8")
        print(json.dumps(res["итог"], ensure_ascii=False, indent=1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def score(part, m, issues, log):
    """Построчное сравнение состояния матрицы с ИЗМЕРЯЕМЫЕ зафиксированного эталона."""
    rows = {r["row"]: r for r in m["строки"]}
    ms = part["ИЗМЕРЯЕМЫЕ"]
    res = []

    def put(pid, cat, why):
        res.append({"позиция": pid, "категория": cat, "пояснение": why})
    for f in part["факты"]:
        put(f"Ф:{f['id']}", "не_измеряется", "факт — во входных данных (чтение документов — P1)")
    for d in part["логические_документы"]:
        put(f"Д:{d['lineage_key']}", "не_измеряется", "границы и вид документа — во входной описи")
    for i, _ in enumerate(ms["идентификация_документов"], 1):
        put(f"И:{i}", "не_измеряется", "опознание документов — во входной описи")
    for x in ms["связи_документ_строка"]:
        pid, row, doc, exp = f"С:{x['row']}={x['документ']}", x["row"], x["документ"], x["ожидается"]
        if row.endswith("|*"):
            neg = log["отклонённые_связи"]
            bad = [c for c in log["принятые_связи"] if c["кандидат"] == "negative_candidates"]
            put(pid, "верно" if neg and not bad else "неподтверждённый_вывод",
                f"отклонено {len(neg)}, принято ошибочно {len(bad)} связей несовместимого вида")
            continue
        r = rows.get(row)
        st = (r or {}).get("presence", {}).get("status")
        if "НЕ засчитывает" in exp:
            ok = r is None or st != "предоставлен"
            nar = [i for i in issues if i["row"] == row and i["klass"] == "НАРУШЕНИЕ"]
            put(pid, "верно" if ok and not nar else ("ложное_замечание" if nar else "неподтверждённый_вывод"),
                f"наличие: {st or 'строки нет'}; нарушений {len(nar)}")
            continue
        if r is None:
            put(pid, "пропуск", "строка не построена")
        elif st == "предоставлен":
            put(pid, "неподтверждённый_вывод", "связь засчитана без подтверждения инженером")
        elif st == "предоставлен_связь_не_подтверждена" and doc in r["presence"]["docs"]:
            put(pid, "верно", "документ связан со строкой, связь ожидает подтверждения инженером")
        else:
            put(pid, "пропуск", f"наличие: {st}")
    checks = ms["требуемость_и_замечания"]
    for i, c in enumerate(checks, 1):
        pid, t = f"П:{i}", c["проверка"]
        if "НАРУШЕНИЯ" in t:
            nar = [x for x in issues if x["klass"] == "НАРУШЕНИЕ"]
            put(pid, "ложное_замечание" if nar else "верно", f"нарушений: {len(nar)} {[x['row'] for x in nar]}")
        elif "уверенностью «высокая»" in t:
            hi = [r["row"] for r in m["строки"] if r["requirement"] == "требуется" and r["confidence"] == "высокая"]
            put(pid, "неподтверждённый_вывод" if hi else "верно", f"строк «требуется / высокая»: {hi}")
        elif "ЦИМ" in t:
            bad = [f["document"] for f in m.get("форматы", []) if f.get("status") not in ("не_применимо",)] + \
                  [r["row"] for r in m["строки"] if r["doc_kind"] in ("ЦИМ", "ЦММ")]
            put(pid, "ложное_замечание" if bad else "верно", f"строк/форматов о модели: {bad}")
        elif "укладку ленты" in t:
            bad = [r["row"] for r in m["строки"] if r["rule"] == "АОСР" and r.get("work_type") == "защита"]
            put(pid, "ложное_замечание" if bad else "верно", f"строк АОСР на ленту: {bad}")
        elif "АООК" in t:
            bad = [r["row"] for r in m["строки"] if r["rule"] in ("АООК", "ПРОТ_ЗАЗЕМЛЕНИЕ")]
            put(pid, "ложное_замечание" if bad else "верно", f"строк АООК/ПРОТ_ЗАЗЕМЛЕНИЕ: {bad}")
        elif t.startswith("W7 и W8"):
            bad = [r["row"] for r in m["строки"] if r["target"] in ("W7", "W8") and r["requirement"] == "требуется"
                   and r["confidence"] == "высокая"] + [x["row"] for x in issues if x["row"].endswith(("|W7", "|W8"))
                                                         and "отсутствует" in x["title"]]
            put(pid, "ложное_замечание" if bad else "верно", f"по W7/W8: {bad}")
        else:
            put(pid, "не_измеряется", "автоматическое сопоставление для этой проверки не задано — проверить вручную")
    cats = {}
    for r in res:
        cats[r["категория"]] = cats.get(r["категория"], 0) + 1
    return {"итог": {"позиций": len(res), **cats,
                     "запросов_ВОПРОС": sum(1 for x in issues if x["klass"] == "ВОПРОС"),
                     "нарушений": sum(1 for x in issues if x["klass"] == "НАРУШЕНИЕ")},
            "по_позициям": res,
            "ограничения": ["матрица работает с подготовленными данными (pilot_input); самостоятельное чтение исходных "
                            "документов — P1", "позиции Ф:/Д:/И: — входные данные, не измеряются",
                            "набор УСЛОВНЫЕ (полнота нормативной требуемости) не оценивается до решения В1–В8"]}


def render(res):
    t = res["итог"]
    lines = ["# P0.2.4 — матрица на копии пилота ЭОМ: сравнение с зафиксированным эталоном", "",
             "| Категория | Позиций |", "|---|---|"]
    for k in ("верно", "пропуск", "ложное_замечание", "неподтверждённый_вывод", "не_измеряется"):
        lines.append(f"| {k} | {t.get(k, 0)} |")
    lines += ["", f"Замечаний системы: нарушений {t['нарушений']}, запросов (ВОПРОС) {t['запросов_ВОПРОС']}.", "",
              "## По позициям", "", "| Позиция | Категория | Пояснение |", "|---|---|---|"]
    lines += [f"| {r['позиция']} | {r['категория']} | {r['пояснение']} |" for r in res["по_позициям"]]
    lines += ["", "## Ограничения", ""] + [f"- {x}" for x in res["ограничения"]]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--frozen", required=True)
    r.add_argument("--pilot", required=True)
    r.add_argument("--input", required=True)
    r.add_argument("--out", required=True)
    a = ap.parse_args()
    run(a.frozen, a.pilot, a.input, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
