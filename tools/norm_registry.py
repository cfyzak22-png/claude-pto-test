#!/usr/bin/env python3
"""Нормативный реестр P0.2.2n и манифест источников из результатов tools/norm_build.py.

    py -I -B tools/norm_registry.py --basis profiles/basis

Пишет profiles/basis/registry_p0.2.2n.json и profiles/basis/sources/sources.json. Тексты пунктов вносятся только
со статусом сверки «сверено» (crosscheck_344.json); несверенные пункты — без текста, с неопределённостью."""
import argparse, hashlib, json, re, sys
from pathlib import Path

RETRIEVED = "2026-11-02"
PORTAL = "Официальный интернет-портал правовой информации (publication.pravo.gov.ru)"
METHOD = ("содержание каждого пункта сверено с OCR официальной публикации (два прохода Windows.Media.Ocr) — "
          "tools/norm_build.py; текст и типографика — legalacts.ru; сверку выполнило ядро Claude ПТО автоматически, "
          "не инженер")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def sources(S):
    pdf344, pdf369 = S / "official_pdf" / "0001202306010019.pdf", S / "official_pdf" / "0001202507220009.pdf"
    return [
        {"key": "344-ОФИЦ-ЗАПИСЬ", "file": "344_official_record.txt", "kind": "официальный", "doc": "344/пр",
         "edition": "исходная", "url": "http://publication.pravo.gov.ru/document/0001202306010019", "publisher": PORTAL,
         "title": "Запись официального опубликования приказа № 344/пр (реквизиты)"},
        {"key": "344-ОФИЦ-OCR", "file": "344_official_ocr.json", "kind": "вторичный", "doc": "344/пр",
         "edition": "исходная", "url": "http://publication.pravo.gov.ru/file/pdf?eoNumber=0001202306010019",
         "publisher": PORTAL, "title": "OCR официального PDF приказа № 344/пр (машинное распознавание, не дословный текст)",
         "note": f"PDF SHA-256 {sha(pdf344)}; official_pdf/0001202306010019.pdf"},
        {"key": "344-ПРОВ-2023", "file": "344_verified_2023.txt", "kind": "проверенный", "doc": "344/пр",
         "edition": "исходная",
         "url": "https://legalacts.ru/doc/prikaz-minstroja-rossii-ot-16052023-n-344pr-ob-utverzhdenii/",
         "publisher": "legalacts.ru (текст) + publication.pravo.gov.ru (сверка)",
         "title": "Приказ № 344/пр, исходная редакция — проверенный текст пунктов", "note": METHOD},
        {"key": "344-ПРОВ-2026", "file": "344_verified_2026-03-01.txt", "kind": "проверенный", "doc": "344/пр",
         "edition": "на:01.03.2026",
         "url": "https://legalacts.ru/doc/prikaz-minstroja-rossii-ot-16052023-n-344pr-ob-utverzhdenii/",
         "publisher": "legalacts.ru (текст) + publication.pravo.gov.ru (сверка 344/пр и 369/пр)",
         "title": "Приказ № 344/пр в редакции с 01.03.2026 (приказ № 369/пр) — проверенный текст пунктов",
         "note": METHOD + "; подпункты «в», «г» п. 5 порядка сверены со сканом приказа № 369/пр"},
        {"key": "369-ОФИЦ-ЗАПИСЬ", "file": "369_official_record.txt", "kind": "официальный", "doc": "369/пр",
         "edition": "исходная", "url": "http://publication.pravo.gov.ru/document/0001202507220009", "publisher": PORTAL,
         "title": "Запись официального опубликования приказа № 369/пр (реквизиты)"},
        {"key": "369-ОФИЦ-OCR", "file": "369_official_ocr.json", "kind": "вторичный", "doc": "369/пр",
         "edition": "исходная", "url": "http://publication.pravo.gov.ru/file/pdf?eoNumber=0001202507220009",
         "publisher": PORTAL, "title": "OCR официального PDF приказа № 369/пр (машинное распознавание)",
         "note": f"PDF SHA-256 {sha(pdf369)}; official_pdf/0001202507220009.pdf"},
        {"key": "ГрК-КП-2026", "file": "grk_52_53_secondary.txt", "kind": "вторичный", "doc": "ГрК РФ",
         "edition": "на:01.09.2026", "url": "https://www.consultant.ru/document/cons_doc_LAW_51040/",
         "publisher": "КонсультантПлюс (некоммерческая интернет-версия)",
         "title": "ГрК РФ, ст. 52 и 53 (ред. от 04.08.2026) — вторичный источник, с официальным текстом не сверен"},
        {"key": "ГОСТ-51872-ЗАПИСЬ", "file": "gost_51872_record.txt", "kind": "официальный", "doc": "ГОСТ Р 51872-2024",
         "edition": "исходная", "url": "https://protect.gost.ru/gost/details/201cb77e-3cec-42a6-a47e-bad3caac224b",
         "publisher": "Росстандарт, портал стандартов (protect.gost.ru)",
         "title": "Запись реестра Росстандарта ГОСТ Р 51872-2024 (реквизиты, статус «Действует»); текст не опубликован"},
    ]


def registry(B):
    cc = json.loads((B / "crosscheck_344.json").read_text(encoding="utf-8"))
    grk = (B / "sources" / "grk_52_53_secondary.txt").read_text(encoding="utf-8").split("\n")
    docs = [
        {"key": "344/пр", "kind": "приказ", "issuer": "Минстрой России", "number": "344/пр", "date": "16.05.2023",
         "title": "Об утверждении состава и порядка ведения исполнительной документации при строительстве, "
                  "реконструкции, капитальном ремонте объектов капитального строительства",
         "valid_from": "01.09.2023", "valid_to": "31.08.2029", "requisites_status": "сверены_с_источником",
         "requisites_source": "344-ОФИЦ-ЗАПИСЬ", "force": "обязательный",
         "note": "зарегистрирован Минюстом 31.05.2023 № 73652; опубликован 01.06.2023 № 0001202306010019; "
                 "приложения 1–5 к составу — рекомендуемые образцы (обязательность не распространяется)"},
        {"key": "369/пр", "kind": "приказ", "issuer": "Минстрой России", "number": "369/пр", "date": "23.06.2025",
         "title": "О внесении изменений в пункт 5 порядка ведения исполнительной документации при строительстве, "
                  "реконструкции, капитальном ремонте объектов капитального строительства, утвержденного приказом "
                  "Министерства строительства и жилищно-коммунального хозяйства Российской Федерации от 16 мая 2023 г. "
                  "№ 344/пр", "valid_from": "01.03.2026", "requisites_status": "сверены_с_источником",
         "requisites_source": "369-ОФИЦ-ЗАПИСЬ", "force": "обязательный",
         "note": "зарегистрирован Минюстом 22.07.2025 № 83006; опубликован 22.07.2025; вступает в силу с 01.03.2026 "
                 "(п. 2, по OCR официального PDF)",
         "amends": [{"doc": "344/пр", "part": "порядок", "clauses": ["5"], "effective_from": "01.03.2026"}]},
        {"key": "ГрК РФ", "kind": "кодекс", "issuer": "", "number": "190-ФЗ", "date": "29.12.2004",
         "title": "Градостроительный кодекс Российской Федерации", "requisites_status": "по_вторичному_источнику",
         "requisites_source": "ГрК-КП-2026", "force": "обязательный",
         "note": "федеральный закон; официальный консолидированный текст (ИПС pravo.gov.ru) недоступен из сети этого "
                 "компьютера"},
        {"key": "ГОСТ Р 51872-2024", "kind": "ГОСТ Р", "issuer": "Росстандарт", "number": "ГОСТ Р 51872-2024",
         "date": "22.10.2024", "title": "Документация исполнительная геодезическая. Правила выполнения",
         "valid_from": "01.11.2024", "requisites_status": "сверены_с_источником",
         "requisites_source": "ГОСТ-51872-ЗАПИСЬ", "force": "добровольный",
         "note": "приказ Росстандарта 1479-ст от 22.10.2024; заменяет ГОСТ Р 51872-2019; национальный стандарт — "
                 "применяется добровольно, обязательность — через ссылку обязательной нормы, договор или проект"},
        {"key": "СП 48.13330.2019", "kind": "СП", "issuer": "Минстрой России", "number": "СП 48.13330.2019",
         "date": "24.12.2019", "title": "Организация строительства", "valid_from": "25.06.2020",
         "requisites_status": "по_вторичному_источнику",
         "requisites_source": "legalacts.ru (приказ Минстроя от 24.12.2019 № 861/пр), NormaCS (изменение № 2, "
                              "приказ № 244/пр от 21.04.2025) — по веб-поиску, официальный текст недоступен",
         "force": "добровольный"},
        {"key": "СП 76.13330.2016", "kind": "СП", "issuer": "Минстрой России", "number": "СП 76.13330.2016",
         "date": "16.12.2016", "title": "Электротехнические устройства", "valid_from": "17.06.2017",
         "requisites_status": "по_вторичному_источнику",
         "requisites_source": "веб-поиск (приказ Минстроя от 16.12.2016 № 955/пр, введён 17.06.2017); официальный текст "
                              "недоступен", "force": "добровольный"},
        {"key": "ПУЭ", "kind": "ПУЭ", "issuer": "", "number": "ПУЭ (издание не установлено)",
         "title": "Правила устройства электроустановок", "requisites_status": "не_сверены",
         "requisites_source": "PLAN_P0.2.md (гл. 2.3, профиль ЭОМ); источник не получен", "force": "не_установлено"},
    ]
    clauses, unc = [], []
    for r in cc:
        if (r["part"], r["no"]) == ("порядок", "5"):
            continue
        v = {"label": "ред. приказа 344/пр", "valid_from": "01.09.2023", "valid_to": "31.08.2029"}
        if r["status"] == "сверено":
            v.update({"text": r["text"], "source": "344-ПРОВ-2023", "page": r["page"]})
        else:
            unc.append({"ref": f"344/пр {r['part']} п. {r['no']}", "kind": "текст_не_проверен",
                        "note": "текст не сверен с официальной публикацией: " + "; ".join(r.get("word_diffs", []))})
        clauses.append({"doc": "344/пр", "part": r["part"], "no": r["no"], "versions": [v]})
    p5 = [r for r in cc if (r["part"], r["no"]) == ("порядок", "5")]
    v1 = {"label": "ред. приказа 344/пр", "valid_from": "01.09.2023", "valid_to": "28.02.2026"}
    v2 = {"label": "ред. приказа 369/пр", "amended_by": "369/пр", "valid_from": "01.03.2026", "valid_to": "31.08.2029"}
    if p5[0]["status"] == "сверено":
        v1.update({"text": p5[0]["text"], "source": "344-ПРОВ-2023", "page": p5[0]["page"]})
    if p5[1]["status"] == "сверено":
        v2.update({"text": p5[1]["text"], "source": "344-ПРОВ-2026", "page": p5[1]["page"], "note": p5[1]["note"]})
    clauses.insert(next(i for i, c in enumerate(clauses) if c["part"] == "порядок" and c["no"] == "6"),
                   {"doc": "344/пр", "part": "порядок", "no": "5", "versions": [v1, v2]})
    for no in ("52", "53"):
        line = next(ln for ln in grk if ln.startswith(f"Статья {no}."))
        clauses.append({"doc": "ГрК РФ", "part": "", "no": f"ст. {no}", "versions": [
            {"label": "ред. от 04.08.2026 (вступ. в силу 01.09.2026), по КонсультантПлюс", "valid_from": "01.09.2026",
             "text": line, "source": "ГрК-КП-2026", "page": 1}]})
    clauses.append({"doc": "ПУЭ", "part": "", "no": "гл. 2.3", "versions": []})
    unc += [
        {"ref": "344/пр", "kind": "иное", "note": "Срок действия: п. 3 приказа — «действует до 1 сентября 2029 г.»; "
                                                   "записан как действие по 31.08.2029 включительно."},
        {"ref": "344/пр", "kind": "иное", "note": "Типографика проверенного текста (тире, кавычки, «N» вместо «№») — по "
                                                   "legalacts.ru; сверено содержание (буквы и цифры), не начертание знаков."},
        {"ref": "344/пр порядок п. 5", "kind": "иное",
         "note": "Официальный текст 369/пр: «Дополнить подпунктами «в», «г» следующего содержания» — точка в конце подп. "
                 "«б» не заменена; сводная редакция legalacts.ru ставит «;». Принят текст по официальным публикациям."},
        {"ref": "369/пр", "kind": "иное", "note": "369/пр изменяет только п. 5 порядка (наименование приказа и текст "
                                                   "по официальной публикации); формы приложений к составу ИД не изменяет."},
        {"ref": "ГрК РФ", "kind": "вторичный_источник", "note": "Тексты ст. 52, 53 — по КонсультантПлюс (ред. от "
                                                                 "04.08.2026); официальный текст не получен; редакции до "
                                                                 "01.09.2026 не внесены."},
        {"ref": "ГОСТ Р 51872-2024", "kind": "текст_отсутствует",
         "note": "Текст стандарта на портале Росстандарта не опубликован (просмотр недоступен); пункты не внесены."},
        {"ref": "СП 48.13330.2019", "kind": "реквизиты_по_вторичному_источнику",
         "note": "Официальный текст недоступен (сайт Минстроя не отвечает); изменение № 3 (проект 2025) — статус не "
                 "установлен; перечень обязательного применения не проверялся."},
        {"ref": "СП 76.13330.2016", "kind": "реквизиты_по_вторичному_источнику",
         "note": "Официальный текст недоступен; изменение № 1 (проект 2023) — статус не установлен."},
    ]
    return {"format": "pto-norm-registry/1",
            "_описание": "Нормативный реестр P0.2.2n по сетевым источникам (получены 02.11.2026). Тексты пунктов — только "
                         "сверенные с официальной публикацией (проверенный источник) или вторичные (не выше B1). "
                         "Сведения об источниках — sources/sources.json.",
            "documents": docs, "clauses": clauses, "uncertainties": unc}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--basis", required=True)
    a = ap.parse_args()
    B = Path(a.basis)
    S = B / "sources"
    src = sources(S)
    for s in src:
        s["sha256"] = sha(S / s["file"])
        s["retrieved"] = RETRIEVED
    (S / "sources.json").write_text(json.dumps({"format": "pto-norm-sources/1", "sources": src}, ensure_ascii=False,
                                               indent=1), encoding="utf-8")
    reg = registry(B)
    (B / "registry_p0.2.2n.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(1 for c in reg["clauses"] for v in c["versions"] if v.get("text"))
    print(json.dumps({"источников": len(src), "документов": len(reg["documents"]), "пунктов": len(reg["clauses"]),
                      "редакций_с_текстом": n}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
