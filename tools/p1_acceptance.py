#!/usr/bin/env python3
"""P1-MVP.2: приёмка на синтетическом контрольном комплекте — отдельные показатели:
  1) полнота извлечения и ложные надёжные прочтения (оценщик p1_eval по разметке, с объёмом оценки);
  2) междокументное сопоставление: найдено / пропущено / лишнее относительно expected_findings.json;
  3) качество доказательств: SHA-256 и файл, страница, зона, цитата содержит значение, запуск читателя, уровень F;
  4) сверка текстового слоя с изображением (сколько значений подтверждено независимым OCR).

    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/p1_acceptance.py --out test_results/p1-mvp.2 [--model fast]

--model fast — стандартные модели Tesseract вместо tessdata_best (как в альтернативной конфигурации аудита)."""
import argparse, hashlib, json, os, re, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
CTRL = ROOT / "tests" / "data" / "p1_control"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="best", choices=("best", "fast"))
    ap.add_argument("--keep", action="store_true", help="сохранить отчёты прогона в <out>/пример_<model>")
    a = ap.parse_args()
    if a.model == "fast":
        os.environ["PTO_OCR_MODEL"] = "fast"
    from pto_reader.reader import read_object
    from pto_reader.pipeline import run
    import p1_eval
    from test_p1_mvp2 import match
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mk = json.loads((CTRL / "markup.json").read_text(encoding="utf-8"))
    exp = json.loads((CTRL / "expected_findings.json").read_text(encoding="utf-8"))
    rd = read_object(CTRL / "object")
    ev = p1_eval.evaluate(rd, mk)
    tmp = Path(tempfile.mkdtemp(prefix="p1acc_"))
    try:
        res = run(CTRL / "object", tmp / "результат")
        issues = res["замечания"]
        found = [{"дефект": e["дефект"], "правило": e["правило"], "документы": e["документы"],
                  "замечание": next((f"{i['ID']} [{i['класс']}] {i['заголовок']}" for i in issues if match(e, i)), None)}
                 for e in exp["ожидаемые"]]
        extra = [f"{i['ID']} [{i['класс']}] {i['правило']}: {i['заголовок']}" for i in issues
                 if not any(match(e, i) for e in exp["ожидаемые"])]
        srcs = [s for i in issues for s in i["источники"] + i["контекст"]]
        obj = CTRL / "object"
        q = {"источников": len(srcs),
             "sha256_совпадает_с_файлом": sum(hashlib.sha256((obj / s["файл"]).read_bytes()).hexdigest() == s["sha256"] for s in srcs),
             "есть_страница_и_зона": sum(bool(s["стр_файла"] and s["зона"]) for s in srcs),
             "цитата_содержит_значение": sum(re.sub(r"\s+", "", s["значение"]) in re.sub(r"\s+", "", s["цитата"]) for s in srcs),
             "запуск_читателя_зарегистрирован": sum(s["источник"].startswith("reader:") for s in srcs),
             "цитата_подтверждена_ядром": sum(bool(s["цитата_подтверждена"]) for s in srcs),
             "по_уровням_F": {f"F{k}": sum(1 for s in srcs if s["F"] == k) for k in (0, 1, 2, 3)},
             "требуют_сверки_OCR": sum(1 for s in srcs if s["требует_сверки"])}
        by_class = {}
        for i in issues:
            by_class[i["класс"]] = by_class.get(i["класс"], 0) + 1
        acc = {"модель_OCR": a.model, "OCR": rd.get("OCR"),
               "1_чтение": {k: ev["итог"][k] for k in ev["итог"] if k != "по_слоям"} | {"по_слоям": ev["итог"]["по_слоям"]},
               "1_чтение_ошибки": [v for v in ev["значения"] if v["оценка"] not in ("верно",)],
               "2_междокументные": {"ожидалось": len(exp["ожидаемые"]),
                                     "найдено": sum(1 for f in found if f["замечание"]),
                                     "пропущено": [f for f in found if not f["замечание"]], "лишних": extra,
                                     "по_классам": by_class, "соответствие": found,
                                     "не_проверено": [x for x in res["журнал_проверок"] if x["итог"] == "не проверено"],
                                     "проверок": res["проверки"]},
               "3_доказательства": q,
               "4_сверка_слоя_с_изображением": res["ядро"]["сверка_слоя_с_изображением"],
               "ядро": {k: res[k] for k in ("целостность_журнала", "происхождение_подтверждено", "исходники_не_изменены")}
                       | {"уровни_F_фактов": res["ядро"]["уровни_F"], "фактов": res["ядро"]["фактов"]},
               "время_с": res["время_с"]}
        (out / f"acceptance_{a.model}.json").write_text(json.dumps(acc, ensure_ascii=False, indent=1), encoding="utf-8")
        if a.keep:
            dst = out / f"пример_{a.model}"
            shutil.rmtree(dst, ignore_errors=True)
            dst.mkdir()
            for f in ("Заключение.docx", "Замечания.xlsx", "Замечания.md", "Техническое_приложение.md", "Техническое_приложение.xlsx", "Результат_проверки.json"):
                shutil.copy2(tmp / "результат" / f, dst / f)
            rv = tmp / "результат" / "Документы с замечаниями"
            if rv.is_dir():
                shutil.copytree(rv, dst / "Документы с замечаниями")
        print(json.dumps({"модель": a.model, "чтение": {k: acc["1_чтение"].get(k) for k in
                                                         ("значений", "верно", "ложных_надёжных", "неоценённых_полей")},
                          "междокументные": {k: acc["2_междокументные"][k] for k in ("ожидалось", "найдено")} |
                          {"лишних": len(extra), "по_классам": by_class},
                          "доказательства": q, "время_с": res["время_с"]}, ensure_ascii=False, indent=1))
        return 0 if (not extra and all(f["замечание"] for f in found)) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
