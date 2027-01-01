#!/usr/bin/env python3
"""Демонстрация P0.2.3 через командную строку ядра: синтетический объект «наружная КЛ-0,4 кВ», настоящая нормативная
база (P0.2.2n), профиль ЭОМ-КЛ-НАР-1кВ. Результат — рабочая матрица комплектности (matrix.json / .csv / .md),
замечания MX_ABSENT и выгрузка — в папку --out. Исходные данные синтетические; 1.3.5, Skills и ИД не затрагиваются.

    python -I -B tools/demo_p023.py --out test_results/p0.2.3/demo"""
import argparse, json, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENG = "инженер"

FILES = {
    "01_ИД/АОСР-1_разработка_траншеи.pdf": "АОСР-1", "01_ИД/АОСР-2_постель.pdf": "АОСР-2",
    "01_ИД/АОСР-3_прокладка_КЛ.pdf": "АОСР-3", "01_ИД/ОЖР.pdf": "ОЖР", "01_ИД/Сертификат_кабель.pdf": "СЕРТ-КАБ",
    "01_ИД/Протокол_изоляции.pdf": "ПРОТ-1", "01_ИД/ИГС_трасса.pdf": "ИГС-1", "01_ИД/ЦИМ_местности.xml": "ЦММ-1",
    "02_РД/РД_ЭС.pdf": "РД-ЭС", "03_Договор/Договор.pdf": "ДОГОВОР", "04_Письма/Письмо_подрядчика.pdf": "ПИСЬМО",
}
DOCS = [("АОСР-1", "АОСР", "ИД"), ("АОСР-2", "АОСР", "ИД"), ("АОСР-3", "АОСР", "ИД"), ("ОЖР", "ОЖР", "ИД"),
        ("СЕРТ-КАБ", "ДК", "ИД"), ("ПРОТ-1", "ПРОТОКОЛ", "ИД"), ("ИГС-1", "ИГС", "ИД"), ("ЦММ-1", "ЦММ", "ИД"),
        ("РД-ЭС", "РД", "РД"), ("ДОГОВОР", "договор", "иное"), ("ПИСЬМО", "письмо", "иное")]
WORKS = [("W01", "Разработка траншеи для КЛ-0,4 кВ"), ("W02", "Устройство постели из песка"),
         ("W03", "Прокладка кабеля АВБбШв 4х120 в траншее"), ("W04", "Прокладка кабеля в трубах методом ГНБ"),
         ("W05", "Укладка сигнальной ленты"), ("W06", "Обратная засыпка траншеи"),
         ("W07", "Монтаж концевых муфт в ВРУ"), ("W08", "Прокладка кабеля по конструкциям ТП"),
         ("W09", "Устройство заземления шкафа"), ("W10", "Фундамент шкафа ШР"),
         ("W11", "Устройство постели и укладка сигнальной ленты")]
MATS = [("M01", "Кабель АВБбШв 4х120"), ("M02", "Муфта соединительная"), ("M03", "Труба ПНД 110"),
        ("M04", "Песок для постели")]


def cli(*args):
    p = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "pto-core.py"), *map(str, args)], capture_output=True,
                       encoding="utf-8", errors="replace", env={"PYTHONIOENCODING": "utf-8", "SYSTEMROOT": "C:\\Windows"})
    if p.returncode not in (0, 1):
        raise SystemExit(f"{args[0]}: {p.stderr}")
    return json.loads(p.stdout) if p.stdout.strip().startswith(("{", "[")) else p.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = (ROOT / a.out).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="pto14_demo23_"))
    try:
        obj, case = tmp / "объект", tmp / "проверка"
        for rel, lin in FILES.items():
            (obj / rel).parent.mkdir(parents=True, exist_ok=True)
            body = '<?xml version="1.0"?><LandXML version="1.2"><!-- synthetic --></LandXML>' if lin == "ЦММ-1" else f"synthetic {lin}"
            (obj / rel).write_bytes(body.encode("utf-8"))
        cli("init-case", "--case", case, "--object-root", obj, "--prefix", "КЛ04", "--engineer", ENG,
            "--role", "agent=агент")
        cli("intake", "--case", case, "--actor", ENG)
        rel = {v: k for k, v in FILES.items()}
        man = tmp / "docs.json"
        man.write_text(json.dumps({"documents": [{"lineage_key": l, "doc_type": t, "layer": ly, "number_raw": l,
                                                  "versions": [{"file": rel[l], "page_from": 1, "page_to": 1,
                                                                "content_fp": f"fp:{l}"}]} for l, t, ly in DOCS]},
                                  ensure_ascii=False), encoding="utf-8")
        cli("load", "--case", case, "--actor", ENG, "--manifest", man)
        subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools" / "load_norm_base.py"), "--case", str(case),
                        "--actor", ENG], check=True, capture_output=True)
        cli("mx-profile", "--case", case, "--actor", ENG, "--file", ROOT / "profiles" / "requirements" / "eom_kl_out_1kv.json")
        doc = lambda t, at, v, s="РД", r="РД-ЭС": {"target": t, "attr": at, "value": v, "source_kind": s, "source_ref": r}  # noqa: E731
        data = {"targets": [{"key": k, "name": n, "source_kind": "РД", "source_ref": "РД-ЭС"} for k, n in WORKS] +
                           [{"key": k, "name": n, "kind": "материал", "source_kind": "РД", "source_ref": "РД-ЭС"} for k, n in MATS],
                "attrs": [doc("ОБЪЕКТ", "режим", "строительство", "договор", "ДОГОВОР"),
                          doc("ОБЪЕКТ", "объект_капитального_строительства", "да"),
                          doc("ОБЪЕКТ", "дата_работ", "10.04.2026–30.06.2026"),
                          doc("ОБЪЕКТ", "отступления_от_ПД", "нет", "инженер", ""),
                          doc("ОБЪЕКТ", "форма_ведения_ИД", "бумажная", "договор", "ДОГОВОР"),
                          doc("ЦММ-1", "форма", "электронный_документ", "инженер", ""),
                          doc("ЦММ-1", "назначение_файла", "инженерная_цифровая_модель_местности", "инженер", ""),
                          doc("ЦММ-1", "дата_документа", "20.05.2026", "инженер", ""),
                          doc("ЦММ-1", "xml_схема", "нет", "инженер", ""),
                          doc("W06", "скрываемость", "да"), doc("W06", "контроль_после_закрытия", "невозможен")]}
        mf = tmp / "object.json"
        mf.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        cli("mx-load", "--case", case, "--actor", ENG, "--manifest", mf)
        appr = cli("mx-approve", "--case", case, "--actor", ENG, "--reason", "проект профиля проверен по РД объекта (синт.)")
        for row, lin in (("АОСР|W01", "АОСР-1"), ("АОСР|W02", "АОСР-2"), ("АОСР|W03", "АОСР-3"), ("ОЖР|ОБЪЕКТ", "ОЖР"),
                         ("ДК|M01", "СЕРТ-КАБ"), ("ПРОТ_ИЗОЛЯЦИЯ|ОБЪЕКТ", "ПРОТ-1"), ("ИГС|ОБЪЕКТ", "ИГС-1")):
            cli("mx-presence", "--case", case, "--actor", ENG, "--row", row, "--status", "предоставлен", "--doc", lin)
        cli("mx-presence", "--case", case, "--actor", ENG, "--row", "АОСР|W05", "--status", "подтверждено_отсутствие",
            "--ref", "ПИСЬМО", "--reason", "подрядчик письмом сообщил: акт на укладку ленты не оформлялся (синт.)")
        cli("mx-presence", "--case", case, "--actor", ENG, "--row", "АОСР|W06", "--status", "подтверждено_отсутствие",
            "--ref", "ПИСЬМО", "--reason", "подрядчик письмом сообщил: акт на обратную засыпку не оформлялся (синт.)")
        m = cli("mx-matrix", "--case", case, "--actor", ENG, "--out", out)
        run = cli("mx-run", "--case", case, "--actor", ENG)
        run2 = cli("mx-run", "--case", case, "--actor", ENG)
        cli("export", "--case", case, "--actor", ENG, "--out", out / "export")
        res = {"утверждение_профиля": appr, "сводка": m["сводка"], "прогон_1": run["итог"], "прогон_2": run2["итог"]}
        (out / "demo_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(res, ensure_ascii=False, indent=1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
