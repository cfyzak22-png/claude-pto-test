"""Чтение папки объекта: поиск файлов, чтение страниц, разделение, вид, реквизиты с происхождением.

    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B -m pto_reader.reader --object <папка> --out <result.json>

Оригиналы только читаются. Неподдерживаемые форматы и ошибки чтения — в «проблемы» на русском языке."""
import argparse, hashlib, json, sys
from pathlib import Path
from . import FORMAT, VERSION
from . import pages as P
from .segment import segment
from .extract import EXTRACT

SUPPORTED = {".pdf": "pdf", ".xlsx": "xlsx", ".docx": "docx"}
KNOWN_UNSUPPORTED = {".dwg": "чертёж DWG (AutoCAD) — не читается; приложите PDF", ".doc": "старый формат Word (.doc) — "
                     "сохраните как .docx", ".xls": "старый формат Excel (.xls) — сохраните как .xlsx",
                     ".jpg": "изображение — поместите сканы в PDF", ".jpeg": "изображение — поместите сканы в PDF",
                     ".png": "изображение — поместите сканы в PDF", ".tif": "изображение — поместите сканы в PDF",
                     ".tiff": "изображение — поместите сканы в PDF", ".zip": "архив — распакуйте в папку объекта",
                     ".rar": "архив — распакуйте в папку объекта"}


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def read_object(root, progress=None, keep_pages=False):
    """keep_pages — сохранить прочитанные страницы (строки с местом) в res["_страницы"][файл] для передачи в ядро."""
    root = Path(root)
    res = {"format": FORMAT, "версия_читателя": VERSION, "папка": str(root), "файлы": [], "документы": [], "проблемы": []}
    oc = P.ocr_choice()
    res["OCR"] = {"tesseract": oc["tesseract"] or "не найден", "модели": oc["модели"], "каталог": oc["каталог"],
                  "запрошено": oc["запрошено"], "причина": oc["причина"],
                  "диагностика": oc.get("диагностика", "")}   # пути — только во внутреннем результате
    files = sorted(f for f in root.rglob("*") if f.is_file() and not f.name.startswith(("~$", ".")))
    ocr_used = [False]
    for n, f in enumerate(files, 1):
        rel = f.relative_to(root).as_posix()
        kind = SUPPORTED.get(f.suffix.lower())
        fi = {"файл": rel, "sha256": sha256(f), "размер": f.stat().st_size, "формат": kind or f.suffix.lower()}
        res["файлы"].append(fi)
        if progress:
            progress(n, len(files), rel)
        if not kind:
            res["проблемы"].append({"файл": rel, "вид": "неподдерживаемый формат",
                                    "сообщение": KNOWN_UNSUPPORTED.get(f.suffix.lower(), f"формат «{f.suffix}» не поддерживается")})
            continue
        try:
            pages = {"pdf": P.read_pdf, "docx": P.read_docx, "xlsx": P.read_xlsx}[kind](f)
        except Exception as e:  # повреждённый или защищённый файл — не останавливает проверку
            res["проблемы"].append({"файл": rel, "вид": "ошибка чтения", "сообщение": f"файл не прочитан: {e}"})
            continue
        for p in pages:
            for i, l in enumerate(p["lines"]):
                l["idx"], l["page"] = i, p["page"]
        if keep_pages:
            res.setdefault("_страницы", {})[rel] = pages
        fi["страниц"] = len(pages)
        fi["методы"] = sorted({p["method"] for p in pages})
        ocr_used[0] = ocr_used[0] or any(str(p["method"]).startswith("ocr") for p in pages)
        for p in pages:
            if p.get("error"):
                res["проблемы"].append({"файл": rel, "вид": "ошибка чтения", "страница": p["page"], "сообщение": p["error"]})
            for w in p.get("warnings", []):
                res["проблемы"].append({"файл": rel, "вид": "неполное чтение", "страница": p["page"], "сообщение": w})
        for d in segment(rel, pages, xlsx=(kind == "xlsx")):
            ex = EXTRACT.get(d["тип"])
            doc = {"файл": rel, "sha256": fi["sha256"], "страницы": d["страницы"], "тип": d["тип"] or "не_установлено",
                   "уверенность_вида": d["уверенность"], "признак": d["признак"],
                   "методы": sorted({p["method"] for p in d["pages"]}), "поля": {}}
            try:   # сбой извлечения одного документа не останавливает проверку остальных (P1-MVP.4)
                doc["поля"] = ex(d, fi) if ex else {}
            except Exception as e:
                doc["не_обработан"] = f"сведения не извлечены: {type(e).__name__}: {e}"
            if d["тип"] == "смета" and not doc.get("не_обработан") and not doc["поля"].get("позиции"):
                doc["не_обработан"] = ("позиции сметы не распознаны — формат таблицы не поддерживается (нет строк с "
                                       "номером позиции, кодом норматива и количеством)")
            for v in list(doc["поля"].values()):   # незаполненные пункты (P1-MVP.4.2) — вопрос инженеру, не нарушение
                if isinstance(v, dict) and v.get("не_заполнено"):
                    no = (doc["поля"].get("номер") or {}).get("value")
                    res["проблемы"].append({"файл": rel, "вид": "реквизит не заполнен", "страница": v.get("page", d["страницы"][0]),
                                            "сообщение": f"{d['тип'] if d['тип'] != 'АОСР' else 'АОСР'}"
                                                         f"{' № ' + str(no) if no else ''} (стр. {d['страницы'][0]}–"
                                                         f"{d['страницы'][1]}), стр. {v.get('page', '?')}: {v['why']}"})
            for i, mt in enumerate(doc["поля"].get("материалы") or [], 1):   # материал п. 3 не разобран — в ручную проверку
                nm = mt.get("наименование") or {}
                if nm.get("value") is None and nm.get("why"):
                    res["проблемы"].append({"файл": rel, "вид": "сведения не разобраны", "страница": nm.get("page", d["страницы"][0]),
                                            "сообщение": f"АОСР (стр. {d['страницы'][0]}–{d['страницы'][1]}), п. 3, материал {i}: "
                                                         f"{nm['why']} — документ качества по этому материалу не проверялся"})
            if doc.get("не_обработан"):
                res["проблемы"].append({"файл": rel, "вид": "документ не обработан", "страница": d["страницы"][0],
                                        "сообщение": f"{'Смета' if d['тип'] == 'смета' else d['тип']} не обработана: "
                                                     f"{doc['не_обработан']}"})
            if not d["тип"]:
                res["проблемы"].append({"файл": rel, "вид": "вид документа не установлен", "страница": d["страницы"][0],
                                        "сообщение": "страница без признаков известного вида документа — требуется "
                                                     "ручное определение"})
            res["документы"].append(doc)
    res["OCR"]["использовано"] = ocr_used[0]
    if ocr_used[0] and oc["запрошено"] == "best" and oc["модели"] != "best":
        res["проблемы"].append({"файл": "", "вид": "модель OCR", "сообщение": oc["причина"]})
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--object", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    r = read_object(a.object)
    Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"файлов": len(r["файлы"]), "документов": len(r["документы"]), "проблем": len(r["проблемы"])},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
