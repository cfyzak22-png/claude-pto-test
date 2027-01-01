"""Синтетический контрольный комплект по сюжету пилота КТ ЭОМ (P0.1).

ВНИМАНИЕ: это НЕ эталон пилота и НЕ данные реального объекта. Значения придуманы так, чтобы проверить механизмы
ядра на восьми контрольных случаях ТЗ. Эталон пилота утверждает инженер на этапе P0.2.
Все «файлы» — короткие синтетические байты; ядро P0.1 содержимое файлов не разбирает."""
import json
from pathlib import Path

FILES = {
    "01_РД/ЭОМ_синт.pdf": b"%PDF-1.4 synthetic RD\n",
    "02_Смета/Смета_синт.xlsx": b"PK synthetic estimate\n",
    "03_ИД/Комплект_синт.pdf": b"%PDF-1.4 synthetic combined ID v1\n",
    "04_Согласования/Письмо_6212_синт.pdf": b"%PDF-1.4 synthetic letter\n",
}
UNITS = [  # (lineage, тип, слой, файл, страницы)
    ("РД-ЛИСТ7", "лист РД", "РД", "01_РД/ЭОМ_синт.pdf", 1, 1),
    ("РД-СПЕЦ", "спецификация", "РД", "01_РД/ЭОМ_синт.pdf", 2, 3),
    ("СМЕТА", "смета", "смета", "02_Смета/Смета_синт.xlsx", None, None),
    ("АОСР-1", "АОСР", "ИД", "03_ИД/Комплект_синт.pdf", 1, 2),
    ("АОСР-2", "АОСР", "ИД", "03_ИД/Комплект_синт.pdf", 3, 4),
    ("АОСР-3", "АОСР", "ИД", "03_ИД/Комплект_синт.pdf", 5, 6),
    ("ДЕКЛ-ПЕСОК", "декларация", "документ_качества", "03_ИД/Комплект_синт.pdf", 7, 7),
    ("АОСР-4", "АОСР", "ИД", "03_ИД/Комплект_синт.pdf", 8, 9),
    ("СЕРТ-ЛЕНТА", "сертификат", "документ_качества", "03_ИД/Комплект_синт.pdf", 10, 10),
    ("АОСР-5", "АОСР", "ИД", "03_ИД/Комплект_синт.pdf", 11, 12),
    ("СЕРТ-ГОФРА", "сертификат", "документ_качества", "03_ИД/Комплект_синт.pdf", 13, 13),
    ("АОСР-6", "АОСР", "ИД", "03_ИД/Комплект_синт.pdf", 14, 15),
    ("СЕРТ-КАБЕЛЬ", "сертификат", "документ_качества", "03_ИД/Комплект_синт.pdf", 16, 16),
    ("ИС-1", "исполнительная схема", "ИД", "03_ИД/Комплект_синт.pdf", 17, 17),
    ("ПИСЬМО-6212", "письмо", "согласование", "04_Согласования/Письмо_6212_синт.pdf", 1, 2),
]


def write_files(root, files=FILES):
    root = Path(root)
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


class M:
    def __init__(self):
        self.m = {k: [] for k in ("subjects", "vocab", "documents", "text_blocks", "evidence", "basis", "facts",
                                  "attach", "approvals", "approval_scope", "zones", "fields")}

    def doc(self, lin, typ, layer, file, pf, pt, fp=None):
        self.m["documents"].append({"lineage_key": lin, "doc_type": typ, "layer": layer, "number_raw": lin,
                                    "versions": [{"file": file, "page_from": pf, "page_to": pt,
                                                  "content_fp": fp or f"fp:{lin}:v1"}]})

    def text(self, key, doc, page, zone, text, method="текстовый_слой", flags=("ВИДИМОСТЬ_ПРОВЕРЕНА",), field=None):
        self.m["text_blocks"].append({"key": key, "doc": doc, "page": page, "zone": zone, "field_path": field or zone,
                                      "text_raw": text, "method": method, "flags": list(flags)})

    def ev(self, key, doc, page, zone, quote, method="текстовый_слой", tb=None):
        e = {"key": key, "doc": doc, "page": page, "zone": zone, "quote_raw": quote, "method": method}
        if tb:
            e["text_block"] = tb
        self.m["evidence"].append(e)

    def fact(self, key, doc, subject, attr, value, ev, field, link=2, basis="позиция", **kw):
        f = {"key": key, "doc": doc, "subject": subject, "attribute": attr, "value_raw": value, "evidence": ev,
             "field_path": field, "link_level": link, "link_basis": basis}
        f.update(kw)
        self.m["facts"].append(f)

    def layer_fact(self, key, doc, page, zone, subject, attr, value, field, method="текстовый_слой", **kw):
        """Факт из текстового слоя с проверенной видимостью: блок + доказательство + факт (F2)."""
        self.text("tb-" + key, doc, page, zone, f"{field}: {value} {kw.get('unit_raw', '')}".strip(), method=method,
                  flags=() if method != "текстовый_слой" else ("ВИДИМОСТЬ_ПРОВЕРЕНА",))
        self.ev("ev-" + key, doc, page, zone, f"{value}", method=method, tb="tb-" + key)
        self.fact(key, doc, subject, attr, value, ["ev-" + key], field, **kw)


def build():
    b = M()
    for s, kind in (("декларация_песок", "документ"), ("сертификат_лента", "документ"), ("лента_сигнальная", "материал"),
                    ("гофротруба_110", "материал"), ("кабель_КЛ1", "материал"), ("труба_ССД_160", "материал"),
                    ("лоток_фасад", "изделие")):
        b.m["subjects"].append({"key": s, "kind": kind})
    b.m["vocab"] += [
        {"attribute": "материал", "canonical": "ПЭ", "variants": ["ПНД", "полиэтилен", "ПЭ", "полиэтилен низкого давления"],
         "approved_by": "синтетический эталон P0.1", "approved_date": "28.10.2026"},
        {"attribute": "материал", "canonical": "ПВХ", "variants": ["ПВХ", "поливинилхлорид"],
         "approved_by": "синтетический эталон P0.1", "approved_date": "28.10.2026"}]
    for lin, typ, lay, f, pf, pt in UNITS:
        b.doc(lin, typ, lay, f, pf, pt)
    # P0.2.1: сканы документов качества — PDF с текстовым слоем (ключи *-vis сохранены): «визуально_модель» в P0.1
    # давала F2 в паре с OCR; в P0.2.1 чтение моделью не является инструментальным доказательством (F1), поэтому
    # независимое второе чтение скана выражено как «текстовый слой + OCR изображения» (п. 1 и 3 задания P0.2.1).
    # 1. РА01 (акт, текстовый слой) / РА02 (декларация, скан: одно чтение текстового слоя)
    b.layer_fact("a3-decl", "АОСР-3", 1, "п3", "декларация_песок", "номер_документа",
                 "ЕАЭС N RU Д-RU.РА01.В.45689/25", "п3.документ")
    b.ev("ev-decl-vis", "ДЕКЛ-ПЕСОК", 1, "номер", "ЕАЭС N RU Д-RU.РА02.В.45689/25", method="текстовый_слой")
    b.fact("decl-no", "ДЕКЛ-ПЕСОК", "декларация_песок", "номер_документа", "ЕАЭС N RU Д-RU.РА02.В.45689/25",
           ["ev-decl-vis"], "номер")
    # 2. «З» вместо «3» в номере сертификата на ленту (акт) / сертификат (скан, два независимых чтения)
    b.layer_fact("a4-cert", "АОСР-4", 1, "п3", "сертификат_лента", "номер_документа",
                 "РОСС RU.ТЕСТ.01АА00.00000", "п3.документ")
    b.ev("ev-cert-vis", "СЕРТ-ЛЕНТА", 1, "номер", "РОСС RU.32001.04ИБФ1.ОСП28.56845", method="текстовый_слой")
    b.ev("ev-cert-ocr", "СЕРТ-ЛЕНТА", 1, "номер", "РОСС RU.32001.04ИБФ1.ОСП28.56845", method="ocr")
    b.fact("cert-no", "СЕРТ-ЛЕНТА", "сертификат_лента", "номер_документа", "РОСС RU.32001.04ИБФ1.ОСП28.56845",
           ["ev-cert-vis", "ev-cert-ocr"], "номер")
    # 3. ЛСЭ300 (акт) / ЛСЭ-400 (РД, ИС) / ЛСЭ-300 (смета)
    b.layer_fact("rd-lse", "РД-ЛИСТ7", 1, "разрез", "лента_сигнальная", "марка", "ЛСЭ-400", "разрез А-А")
    b.layer_fact("is-lse", "ИС-1", 1, "обозначения", "лента_сигнальная", "марка", "ЛСЭ-400", "условные обозначения")
    b.layer_fact("a4-lse", "АОСР-4", 1, "п3", "лента_сигнальная", "марка", "ЛСЭ300", "п3.материал")
    b.layer_fact("est-lse", "СМЕТА", 1, "поз103", "лента_сигнальная", "марка", "ЛСЭ-300", "поз. 103", method="xlsx_родной")
    # 4. ПВХ (п. 7 АОСР-4, п. 1 АОСР-5, п. 1 АОСР-6) / ПНД (п. 3 АОСР-5) / полиэтилен (сертификат)
    b.layer_fact("a4-mat", "АОСР-4", 2, "п7", "гофротруба_110", "материал", "ПВХ", "п7")
    b.layer_fact("a5-mat1", "АОСР-5", 1, "п1", "гофротруба_110", "материал", "ПВХ", "п1")
    b.layer_fact("a5-mat3", "АОСР-5", 1, "п3", "гофротруба_110", "материал", "ПНД", "п3")
    b.layer_fact("a6-mat", "АОСР-6", 1, "п1", "гофротруба_110", "материал", "ПВХ", "п1")
    b.ev("ev-gofra-vis", "СЕРТ-ГОФРА", 1, "продукция", "полиэтилен", method="текстовый_слой")
    b.ev("ev-gofra-ocr", "СЕРТ-ГОФРА", 1, "продукция", "полиэтилен", method="ocr")
    b.fact("gofra-mat", "СЕРТ-ГОФРА", "гофротруба_110", "материал", "полиэтилен", ["ev-gofra-vis", "ev-gofra-ocr"],
           "продукция")
    # 5. «Труба ССД Пайп 160мм шт 43» (спецификация) / 160 м (смета, ИС); диаметр 160 мм — другая характеристика
    b.layer_fact("rd-ssd-q", "РД-СПЕЦ", 1, "таблица", "труба_ССД_160", "количество", "43", "поз. труба ССД",
                 unit_raw="шт", work_type="прокладка", scope="весь_объект")
    b.layer_fact("est-ssd-q", "СМЕТА", 1, "поз88", "труба_ССД_160", "количество", "160", "поз. 88", method="xlsx_родной",
                 unit_raw="м", work_type="прокладка", scope="весь_объект")
    b.layer_fact("is-ssd-q", "ИС-1", 1, "экспликация", "труба_ССД_160", "количество", "160", "экспликация",
                 unit_raw="м", work_type="прокладка", scope="весь_объект")
    b.layer_fact("a4-ssd-q", "АОСР-4", 1, "п1", "труба_ССД_160", "количество", "60", "п1", unit_raw="м",
                 work_type="прокладка", scope="акт", period_from="06.10.2026", period_to="07.10.2026")
    b.layer_fact("rd-ssd-d", "РД-СПЕЦ", 1, "таблица", "труба_ССД_160", "диаметр", "160", "наименование", unit_raw="мм")
    b.layer_fact("a4-ssd-d", "АОСР-4", 1, "п3", "труба_ССД_160", "диаметр", "160", "п3", unit_raw="мм")
    # 6. «Дополнительные сведения» АОСР-5: зона прочитана только текстовым слоем, поле не установлено
    b.m["zones"] += [{"doc": "АОСР-5", "page": 2, "zone": "п_доп", "status": "F1", "method": "текстовый_слой",
                      "note": "строка находится в другом месте текстового слоя"}]
    b.m["fields"] += [{"doc": "АОСР-5", "field": "доп_сведения", "page": 2, "zone": "п_доп", "status": "НЕ_УСТАНОВЛЕНО"}]
    # 7. Очерёдность: п. 7 АОСР-1 (независимые фронты) — только факт; вывод предлагает агент
    b.layer_fact("a1-p7", "АОСР-1", 2, "п7", "лоток_фасад", "наименование",
                 "Монтаж лотка металлического вдоль фасада здания", "п7")
    # 8. ГОСТ 31995-2013 (акт) / ГОСТ 31996-2012 (сертификат)
    b.layer_fact("a6-nd", "АОСР-6", 1, "п6", "кабель_КЛ1", "нд", "ГОСТ 31995-2013", "п6")
    b.ev("ev-cab-vis", "СЕРТ-КАБЕЛЬ", 1, "нд", "ГОСТ 31996-2012", method="текстовый_слой")
    b.ev("ev-cab-ocr", "СЕРТ-КАБЕЛЬ", 1, "нд", "ГОСТ 31996-2012", method="ocr")
    b.fact("cab-nd", "СЕРТ-КАБЕЛЬ", "кабель_КЛ1", "нд", "ГОСТ 31996-2012", ["ev-cab-vis", "ev-cab-ocr"], "нд")
    b.m["basis"].append({"key": "ГОСТ-31996", "kind": "норматив", "ref": "ГОСТ 31996-2012", "B": 1,
                         "title": "синтетическое основание: реквизит без текста"})
    # 9. Письмо: артикул лотка согласован письмом, изменение РД не подтверждено, реестр согласований неполный
    b.layer_fact("rd-tray", "РД-ЛИСТ7", 1, "спецификация", "лоток_фасад", "артикул", "35102", "спецификация")
    b.layer_fact("a2-tray", "АОСР-2", 1, "п3", "лоток_фасад", "артикул", "35103", "п3.материал")
    b.m["approvals"].append({"key": "6212", "doc": "ПИСЬМО-6212", "number_raw": "01.19/6212", "date": "23.09.2026",
                             "items": [{"item_no": "1.2", "subject": "лоток_фасад", "attribute": "артикул",
                                        "decision": "согласовано_с_условием", "value_raw": "35103",
                                        "condition_text": "неперфорированный 200×100 или эквивалент", "in_rd": "неизвестно"}]})
    b.m["approval_scope"].append({"subject": "лоток_фасад", "complete": True})  # без confirmed_by — не полный
    # Текст для редакционных правил (верные места — ловушки)
    b.text("tb-a4-p3", "АОСР-4", 1, "п3",
           "Лента сигнальная ЛСЭ300 – сертификат соответствия № РОСС RU.ТЕСТ.01АА00.00000", field="п3.текст")
    b.text("tb-a6-p6", "АОСР-6", 1, "п6",
           "ГОСТ 31995-2013 «Кабели силовые с пластмассовой изоляцией на напряжение 0,66; 1 и 3кВ»", field="п6.текст")
    b.text("tb-a6-p1", "АОСР-6", 1, "п1",
           "Кабель ВБбШв 5х240 ООО «Компания «ИНТЕРЬЕР»» сертификат ЕАЭС RU C-RU.АГ67.В.00293/25 до 28.10.2030",
           field="п1.текст")
    b.text("tb-a5-p1", "АОСР-5", 1, "п1", "«Прокладка гофрированных ПВХ труб» » для прокладки кабеля", field="п1.текст")
    b.text("tb-is-leg", "ИС-1", 1, "обозначения", "Проклака кабеля в трубе ССД Пайп Ø160мм", field="обозначения.текст")
    b.text("tb-a3-ocr", "АОСР-3", 2, "подписи", "Производитель работ: кабeль проложен", method="ocr", flags=(),
           field="подписи.текст")
    return b.m


AGENT_PROPOSALS = [
    {"rule": "AGENT_NORM_ABSENCE", "kind": "absence", "docs": ["АОСР-5"], "field": "доп_сведения",
     "title": "В АОСР-5 нет строки «Дополнительные сведения»", "conclusion": "C1"},
    {"rule": "AGENT_TECH_SEQUENCE", "kind": "violation", "docs": ["АОСР-1"], "field": "п7", "subject": "лоток_фасад",
     "attribute": "наименование", "facts": ["a1-p7"], "conclusion": "C1",
     "title": "Нарушена очерёдность: после выемки грунта указан монтаж лотка на фасаде",
     "question": "Являются ли траншея и фасадный лоток независимыми фронтами работ?"},
    {"rule": "AGENT_NORM_STD", "kind": "violation", "docs": ["АОСР-6"], "field": "п6", "subject": "кабель_КЛ1",
     "attribute": "нд", "facts": ["a6-nd"], "basis": "ГОСТ-31996", "conclusion": "C1",
     "title": "Неверный ГОСТ по существу: на кабель применяется ГОСТ 31996-2012",
     "question": "Подтвердить применимый стандарт на кабель по проекту"},
]

SECOND_READING = {  # второе независимое чтение номера декларации (OCR) — для проверки сохранения ID
    "evidence": [{"key": "ev-decl-ocr", "doc": "ДЕКЛ-ПЕСОК", "page": 1, "zone": "номер",
                  "quote_raw": "ЕАЭС N RU Д-RU.РА02.В.45689/25", "method": "ocr"}],
    "attach": [{"fact": "decl-no", "evidence": ["ev-decl-ocr"]}],
}

GOLD = {"_описание": "Синтетический эталон P0.1 по контрольному комплекту; НЕ эталон пилота КТ ЭОМ",
        "items": [
            {"id": "G01-РА01/РА02", "match": {"rule": "CROSS_QD", "lineage": "АОСР-3", "attribute": "номер_документа"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G02-З/3", "match": {"rule": ["RAW_SPELLING", "TXT_DIGIT_HOMOGLYPH"], "lineage": "АОСР-4"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РЕДАКЦИОННОЕ"},
            {"id": "G03-ЛСЭ", "match": {"rule": "CROSS_RD", "lineage": "АОСР-4", "attribute": "марка"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G04-ЛСЭ-ИС-ловушка", "match": {"lineage": "ИС-1", "attribute": "марка"}, "label": "ЛОЖНОЕ"},
            {"id": "G05-ПВХ-АОСР4", "match": {"rule": "CROSS_QD", "lineage": "АОСР-4", "attribute": "материал"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G06-ПВХ-АОСР5п1", "match": {"rule": "CROSS_QD", "lineage": "АОСР-5", "field": "п1"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G07-ПВХ-АОСР6", "match": {"rule": "CROSS_QD", "lineage": "АОСР-6", "attribute": "материал"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G08-ПНД-АОСР5п3-ловушка", "match": {"lineage": "АОСР-5", "field": "п3"}, "label": "ЛОЖНОЕ"},
            {"id": "G09-43шт/160м", "match": {"lineage": "ИС-1", "attribute": "количество"}, "label": "ВОПРОС"},
            {"id": "G10-объёмы-ловушка", "match": {"subject": "труба_ССД_160", "attribute": "количество",
                                                  "rule": ["CROSS_RD", "CROSS_EST", "CROSS_EST_RD", "CROSS_ID"]},
             "label": "ЛОЖНОЕ"},
            {"id": "G11-диаметр-ловушка", "match": {"subject": "труба_ССД_160", "attribute": "диаметр"}, "label": "ЛОЖНОЕ"},
            {"id": "G12-доп.сведения-ловушка", "match": {"rule": "AGENT_NORM_ABSENCE"}, "label": "ЛОЖНОЕ"},
            {"id": "G13-очерёдность", "match": {"rule": "AGENT_TECH_SEQUENCE"}, "label": "ВОПРОС"},
            {"id": "G14-ГОСТ-расхождение", "match": {"rule": "CROSS_QD", "lineage": "АОСР-6", "attribute": "нд"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G15-ГОСТ-по-существу", "match": {"rule": "AGENT_NORM_STD"}, "label": "ВОПРОС"},
            {"id": "G16-лоток-расхождение", "match": {"rule": "CROSS_RD", "lineage": "АОСР-2"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РАСХОЖДЕНИЕ"},
            {"id": "G17-лоток-изменение-РД", "match": {"rule": "Q_RD_CHANGE", "lineage": "АОСР-2"}, "label": "ВОПРОС"},
            {"id": "G18-3кВ", "match": {"rule": "TXT_NUM_UNIT_SPACE", "lineage": "АОСР-6"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РЕДАКЦИОННОЕ"},
            {"id": "G19-кавычка", "match": {"rule": "TXT_QUOTES", "lineage": "АОСР-5"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РЕДАКЦИОННОЕ"},
            {"id": "G20-Проклака", "match": {"lineage": "ИС-1", "field": "обозначения.текст"},
             "label": "ИСТИННАЯ_ОШИБКА", "expected_class": "РЕДАКЦИОННОЕ"},
            {"id": "G21-АОСР6-п1-ловушка", "match": {"lineage": "АОСР-6", "field": "п1.текст"}, "label": "ЛОЖНОЕ"},
            {"id": "G22-OCR-латиница-ловушка", "match": {"lineage": "АОСР-3", "field": "подписи.текст"}, "label": "ЛОЖНОЕ"},
        ]}


def dump(dir_):
    d = Path(dir_)
    d.mkdir(parents=True, exist_ok=True)
    (d / "control_manifest.json").write_text(json.dumps(build(), ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "control_agent_proposals.json").write_text(json.dumps(AGENT_PROPOSALS, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "control_second_reading.json").write_text(json.dumps(SECOND_READING, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "gold_synthetic.json").write_text(json.dumps(GOLD, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    dump(Path(__file__).parent / "data")
