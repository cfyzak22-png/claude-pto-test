"""Сквозной путь P1-MVP.2: папка объекта → автоматическое чтение → ядро 1.4 → междокументные проверки → замечания.

    C:\\PTO-AI\\Claude_PTO_1.4_env\\Scripts\\python.exe -I -B tools/p1_check.py --object <папка> --out <папка результата>
    (или окно: «Проверить_документы.bat»)

Пользователь не создаёт промежуточных JSON: вывод читателя, манифесты и запуски формируются здесь и сохраняются в
папке проверки (для проверяемости), а загружаются в ядро существующими механизмами:
  * опись (intake): SHA-256 каждого файла, версии;
  * документы и их места (файл, страницы) — инженер;
  * запуски читателя (reader_run): по одному на файл и метод — pdfplumber (текстовый слой), Tesseract (OCR сканов и
    сверка изображения страниц с текстовым слоем), python-docx, openpyxl; вывод копируется ядром, SHA-256 входа и
    вывода сверяются — участник с ролью читателя;
  * текстовые блоки (дословно = блок вывода), подтверждения независимым чтением того же места, доказательства
    (страница, зона, цитата, метод) — читатель; факты (значение дословно, поле, связь с объектом) — инженер.
Уровень F вычисляет ядро по происхождению: одно чтение — F1; родной DOCX/XLSX — F2; текстовый слой, совпавший с
независимым OCR того же места, — F2; OCR сканов — не выше F1 (заявленный уровень ограничен F1, флаг LOW_QUALITY)
независимо от уверенности OCR. Метод «человек» (F3) здесь не создаётся никогда: это сверка инженером."""
import argparse, json, os, re, shutil, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pto_core.store import Store  # noqa: E402
from pto_core import intake as I, manifest as M, findings as FI, export as E, provenance as PV, crosscheck as X  # noqa: E402
from pto_core import xdoc as XD  # noqa: E402
from pto_core.util import PtoError, check_separate, sha256_file, write_json  # noqa: E402
from pto_reader import VERSION  # noqa: E402
from pto_reader import pages as PG  # noqa: E402
from pto_reader.reader import read_object  # noqa: E402

READER = "читатель P1 (автоматическое чтение)"
METHOD = {"текстовый_слой": "текстовый_слой", "docx": "docx_родной", "xlsx": "xlsx_родной"}
LAYER = {"АОСР": "ИД", "исполнительная схема": "ИД", "сертификат": "документ_качества", "декларация": "документ_качества",
         "паспорт": "документ_качества", "РД": "РД", "смета": "смета", "письмо": "согласование"}
ABBR = {"АОСР": "АОСР", "исполнительная схема": "ИС", "сертификат": "Сертификат", "декларация": "Декларация",
        "РД": "РД", "смета": "Смета", "письмо": "Письмо", "не_установлено": "Документ"}


def method_of(m):
    return METHOD.get(m) or ("ocr" if m.startswith("ocr") else m)


def tool_of(m):
    return {"текстовый_слой": "pdfplumber", "docx_родной": "python-docx", "xlsx_родной": "openpyxl", "ocr": "Tesseract"}[m]


def tool_version(tool):
    try:
        if tool == "pdfplumber":
            import pdfplumber
            return pdfplumber.__version__
        if tool == "openpyxl":
            import openpyxl
            return openpyxl.__version__
        if tool == "python-docx":
            from importlib.metadata import version
            return version("python-docx")
        if tool == "Tesseract":
            import subprocess
            exe = PG.tesseract()[0]
            r = subprocess.run([exe, "--version"], capture_output=True, encoding="utf-8", errors="replace")
            return (r.stdout or r.stderr).split("\n")[0].strip()
    except Exception:
        return "неизвестна"
    return ""


# ---- зоны: одна строка, диапазон строк ----

def zone_of(lines):
    """Зона блока по строкам: «с.N стр.i» или «с.N стр.i–j»; для DOCX/XLSX — зона строки (абзац, ячейка, лист)."""
    if all(l.get("zone") for l in lines):
        return " + ".join(l["zone"] for l in lines)
    a, b = lines[0], lines[-1]
    if len(lines) == 1:
        return f"с.{a['page']} стр.{a['idx'] + 1}"
    if a["page"] == b["page"]:
        return f"с.{a['page']} стр.{a['idx'] + 1}–{b['idx'] + 1}"
    return f"с.{a['page']} стр.{a['idx'] + 1} – с.{b['page']} стр.{b['idx'] + 1}"


def bbox_of(lines):
    bs = [l.get("bbox") for l in lines]
    if not all(bs) or len({l["page"] for l in lines}) > 1:
        return None
    return [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]


class Plan:
    """Сборка вывода читателя и манифестов из результата чтения."""

    def __init__(self, read, case_dir):
        self.read, self.case = read, Path(case_dir)
        self.pages = read.pop("_страницы", {})
        self.files = {f["файл"]: f for f in read["файлы"]}
        self.blocks = {}       # (файл, метод) -> {(page, zone): block}
        self.documents, self.text_blocks, self.evidence, self.facts, self.subjects = [], {}, {}, [], {}
        self.confirm_pages = {}  # файл -> множество страниц с текстовым слоем, на которых нужны блоки сверки
        self.value_confirm = {}  # файл -> {страница: [(зона, рамка, поле)]} — точная сверка значений с изображением
        self.places = {}         # «документ|поле» -> место значения для рецензирования копий (P1-MVP.3)
        self.lineages = {}
        self.unmapped = []

    def line(self, rel, page, idx):
        for p in self.pages[rel]:
            if p["page"] == page:
                return p["lines"][idx]
        raise KeyError((rel, page, idx))

    def block(self, rel, lines):
        """Блок вывода читателя для строк (одна строка или диапазон) — регистрируется один раз на зону."""
        m = method_of(lines[0]["method"])
        zone = zone_of(lines)
        key = (lines[0]["page"], zone)
        bl = self.blocks.setdefault((rel, m), {})
        if key not in bl:
            bl[key] = {"page": lines[0]["page"], "zone": zone, "field_path": "", "text": " ".join(l["text"] for l in lines),
                       "bbox": bbox_of(lines)}
            if m == "текстовый_слой" and bbox_of(lines):
                self.confirm_pages.setdefault(rel, set()).add(lines[0]["page"])
        return m, bl[key]

    def value_block(self, rel, line, field, raw, start=None):
        """Блок значения: дословный фрагмент строки в поле field (зона — строка + поле). Для текстового слоя — рамка
        фрагмента по символам, чтобы независимое OCR читало ровно это место."""
        m = method_of(line["method"])
        zone = f"{zone_of([line])} | {field}"
        bl = self.blocks.setdefault((rel, m), {})
        key = (line["page"], zone)
        if key not in bl:
            bbox = PG.char_box(line, raw, start) if m == "текстовый_слой" else None
            bl[key] = {"page": line["page"], "zone": zone, "field_path": field, "text": raw, "bbox": bbox}
            if bbox:
                self.value_confirm.setdefault(rel, {}).setdefault(line["page"], []).append((zone, bbox, field))
        return m, bl[key]

    def place(self, lin, d, field, raw, v, ctx_lines):
        """Место значения для отметки в копии документа: файл, страница, строка/абзац/ячейка, смещение в строке и
        точная рамка (символы текстового слоя или слова OCR). Неоднозначное место — без рамки и без смещения."""
        rel = d["файл"]
        vl = v.get("lines") or []
        pl = {"файл": rel, "документ": lin, "поле": field, "значение": raw, "точно": False,
              "причина": "значение занимает несколько строк" if len(vl) > 1 else ""}
        if len(vl) == 1:
            L = self.line(rel, *vl[0])
            st = PG.value_start(L, raw, v.get("char_start"))
            m = method_of(L["method"])
            pl.update({"страница": L["page"], "метод": m, "строка": L["text"], "зона_строки": L.get("zone") or "",
                       "рамка_строки": L.get("bbox"), "смещение": st, "ячейки": L.get("cells")})
            if st is None:
                pl["причина"] = ("значение встречается в строке несколько раз — место неоднозначно" if raw
                                 and L["text"].count(raw) > 1 else "значение не найдено дословно в строке")
            elif m == "текстовый_слой":
                pl["рамка"] = PG.char_box(L, raw, st)
                pl["точно"] = bool(pl["рамка"])
                pl["причина"] = "" if pl["точно"] else "рамки символов текстового слоя не совпали с текстом"
            elif m == "ocr":
                pl["рамка"] = PG.word_box(L, raw, st)
                pl["точно"] = bool(pl["рамка"])   # проверяется повторным OCR рамки при рецензировании
                pl["причина"] = "" if pl["точно"] else "нет рамок слов OCR"
            else:  # docx / xlsx: место — абзац или ячейка и смещение
                pl["точно"] = True
        elif ctx_lines:
            pl["страница"] = ctx_lines[0]["page"]
        self.places[f"{lin}|{field}"] = pl

    def _tb(self, lin, d, m, blk, rel):
        dpage = blk["page"] - d["страницы"][0] + 1
        tbk = f"TB|{lin}|{blk['zone']}"
        self.text_blocks.setdefault(tbk, {"key": tbk, "doc": lin, "page": dpage, "zone": blk["zone"],
                                          "field_path": blk["field_path"], "text_raw": blk["text"], "method": m,
                                          "reader_run": run_key(rel, m)})
        return tbk, dpage

    # ---- документы ----
    def lineage(self, d):
        t = d["тип"]
        no = (d["поля"].get("номер") or {})
        num = no.get("value") if not no.get("needs_visual") else None
        base = f"{ABBR.get(t, t)}" + (f" № {num}" if num else "")
        loc = f"{Path(d['файл']).name} с.{d['страницы'][0]}" + (f"–{d['страницы'][1]}" if d["страницы"][1] != d["страницы"][0] else "")
        lin = f"{base} [{loc}]"
        n = 2
        while lin in self.lineages:
            lin = f"{base} [{loc}] ({n})"
            n += 1
        self.lineages[lin] = d
        return lin

    def build(self):
        for d in self.read["документы"]:
            lin = self.lineage(d)
            d["_lineage"] = lin
            self.documents.append({"lineage_key": lin, "doc_type": d["тип"], "layer": LAYER.get(d["тип"], "иное"),
                                   "number_raw": str((d["поля"].get("номер") or {}).get("value") or ""),
                                   "title": f"{d['тип']} ({d['файл']}, с. {d['страницы'][0]}–{d['страницы'][1]})",
                                   "versions": [{"file": d["файл"], "page_from": d["страницы"][0],
                                                 "page_to": d["страницы"][1]}]})
            fn = FACTS.get(d["тип"])
            if fn and not d.get("не_обработан"):
                snap = (len(self.facts), set(self.evidence), set(self.subjects), set(self.places))
                try:   # сбой одного документа (в т. ч. повтор ключа факта) не останавливает проверку остальных
                    fn(self, d, lin)
                except Exception as e:
                    n, ev, sb, pl = snap
                    del self.facts[n:]
                    for dct, keep in ((self.evidence, ev), (self.subjects, sb), (self.places, pl)):
                        for k in set(dct) - keep:
                            del dct[k]
                    d["не_обработан"] = f"сведения не переданы в проверку: {e}"
                    self.read["проблемы"].append({"файл": d["файл"], "вид": "документ не обработан",
                                                  "страница": d["страницы"][0],
                                                  "сообщение": f"{'Смета' if d['тип'] == 'смета' else d['тип']} не "
                                                               f"обработана: {d['не_обработан']}"})
        return self

    # ---- факт с доказательством ----
    def fact(self, d, lin, field, attr, v, value_raw=None, vtype=None, unit=None, quote_lines=None, quote=None):
        """Факт из извлечённого значения v: доказательство — блок строк значения (или quote_lines), цитата — точный
        фрагмент. Значение дословно должно содержаться в цитате (иначе ядро даст F0 — значение не подтверждено)."""
        if not isinstance(v, dict) or v.get("value") is None:
            return None
        # пустое или пробельное значение не становится фактом (ядро отклоняет пустой value_raw и остановило бы
        # загрузку всего комплекта): проверяется ДО создания доказательств, субъектов и фактов (P1-MVP.4.2)
        raw0 = value_raw if value_raw is not None else (v.get("raw") if isinstance(v.get("raw"), str) else v["value"])
        if (isinstance(v["value"], str) and not v["value"].strip()) or not str(raw0).strip():
            self.read["проблемы"].append({"файл": d["файл"], "вид": "реквизит не заполнен", "страница": v.get("page"),
                                          "сообщение": f"{lin}: поле «{field}» пустое — значение не передано в "
                                                       f"проверку"})
            return None
        rel = d["файл"]
        refs = quote_lines or v.get("lines")
        if not refs:
            self.unmapped.append({"документ": lin, "поле": field, "причина": "нет места значения"})
            return None
        lines = [self.line(rel, p, i) for p, i in refs]
        m, blk = self.block(rel, lines)
        q = quote if quote is not None else blk["text"]
        raw = str(value_raw if value_raw is not None else (v.get("raw") if isinstance(v.get("raw"), str) else v["value"]))
        evs = []
        # 1) доказательство уровня значения: дословный фрагмент в своей строке (поле — своё, не соседнее)
        vl = v.get("lines") or []
        self.place(lin, d, field, raw, v, lines)
        if len(vl) == 1:
            L = self.line(rel, *vl[0])
            if raw and raw in L["text"]:
                vm, vb = self.value_block(rel, L, field, raw, v.get("char_start"))
                tbk, dpage = self._tb(lin, d, vm, vb, rel)
                ek = f"EV|{lin}|{field}"
                self.evidence[ek] = {"key": ek, "doc": lin, "page": dpage, "zone": vb["zone"], "quote_raw": raw,
                                     "method": vm, "text_block": tbk, "field_path": field, "bbox": vb.get("bbox"),
                                     "note": f"файл {rel}, стр. файла {vb['page']}; значение в строке «{L['text']}»"}
                evs.append(ek)
        # 2) доказательство-контекст: строка, диапазон строк или фрагмент материала целиком
        tbk, dpage = self._tb(lin, d, m, blk, rel)
        ek = f"EV|{lin}|{field}|контекст"
        self.evidence[ek] = {"key": ek, "doc": lin, "page": dpage, "zone": blk["zone"], "quote_raw": q, "method": m,
                             "text_block": tbk, "field_path": field, "bbox": blk.get("bbox"),
                             "note": f"файл {rel}, стр. файла {blk['page']}; {v.get('visual_reason') or 'чтение ' + m}"}
        evs.append(ek)
        subj = f"{lin}|{field.split('.')[0]}"
        self.subjects.setdefault(subj, {"key": subj, "kind": "реквизит документа", "name": f"{lin}: {field.split('.')[0]}"})
        flags = ["LOW_QUALITY"] if v.get("needs_visual") else []
        if any(x["key"] == f"{lin}|{field}" for x in self.facts):
            raise ValueError(f"повтор ключа факта «{lin}|{field}» — значения документа не различаются однозначно")
        f = {"key": f"{lin}|{field}", "doc": lin, "subject": subj, "attribute": attr, "value_raw": raw,
             "field_path": field, "evidence": evs, "flags": flags, "link_level": 2,
             "link_basis": "одна_графа_документа"}
        if vtype:
            f["value_type"] = vtype
        if unit:
            f["unit_raw"] = unit
        if v.get("needs_visual"):
            f["F"] = 1  # заявленный уровень может только понизить вычисленный: OCR не выше F1 до сверки инженером
        self.facts.append(f)
        return f


def object_name(read):
    """Название объекта из подтверждённых реквизитов АОСР (цифровой текст, не OCR). Разные названия или их
    отсутствие — «Название объекта не определено» с причиной; имя папки названием объекта не считается."""
    vals = [(d["поля"]["объект"], d) for d in read["документы"] if d["тип"] == "АОСР"
            and isinstance(d["поля"].get("объект"), dict) and d["поля"]["объект"].get("value")]
    sure = [(v, d) for v, d in vals if not v.get("needs_visual")]
    names = sorted({" ".join(v["value"].split()) for v, _ in sure})
    src = [{"файл": d["файл"], "страница": v["page"], "цитата": v["quote"]} for v, d in sure]
    if len(names) == 1:
        return {"значение": names[0], "статус": "подтверждено", "источники": src}
    why = ("в АОСР указаны разные названия: " + "; ".join(names)) if names else         ("название прочитано только OCR — требуется сверка" if vals else "в документах реквизит «Объект» не найден")
    return {"значение": "Название объекта не определено", "статус": "не определено", "причина": why, "источники": src}


ST_DONE, ST_PARTIAL, ST_NONE = "Проверка выполнена", "Проверка частично выполнена", "Проверка не выполнена"


def coverage(read, P, journal, issues=()):
    """Покрытие проверки (P1-MVP.4): сколько файлов и документов прочитано и опознано, сколько проверок действительно
    выполнено и что осталось непроверенным. Итог «выполнена» — только если опознаны все документы, все файлы прочитаны
    и все проверки выполнены; ни одной выполненной проверки — «не выполнена» (вывод «замечаний нет» не делается)."""
    from pto_core.xdoc import RULE_TITLES
    docs = P.read["документы"]
    lin_file = {d["_lineage"]: d["файл"] for d in docs if d.get("_lineage")}
    bad_files = {p["файл"] for p in read["проблемы"] if p["вид"] in ("неподдерживаемый формат", "ошибка чтения")
                 and not p.get("страница")}
    untyped = [d for d in docs if d["тип"] == "не_установлено"]
    failed = [d for d in docs if d.get("не_обработан")]
    done = [x for x in journal if x["итог"] in ("соответствует", "замечание")]
    # документы, значения которых вошли в доказательства или контекст замечаний (например, решение письма о замене),
    # участвовали в выполненной проверке, даже если в журнале проверки указаны только сравниваемые документы
    used = {s["документ"] for i in issues for s in list(i.get("источники", [])) + list(i.get("контекст", []))}
    skipped = [x for x in journal if x["итог"] == "не проверено"]
    by_rule = {}
    for x in journal:
        r = by_rule.setdefault(RULE_TITLES.get(x["проверка"], x["проверка"]), {"выполнено": 0, "не_выполнено": 0})
        r["выполнено" if x in done else "не_выполнено"] += 1
    files = {}
    for f in read["файлы"]:
        rel = f["файл"]
        ds = [d for d in docs if d["файл"] == rel]
        lins = {d.get("_lineage") for d in ds}
        files[rel] = {"документов": len(ds), "опознано": sum(1 for d in ds if d["тип"] != "не_установлено"),
                      "не_обработано": sum(1 for d in ds if d.get("не_обработан")),
                      "проверок_выполнено": sum(1 for x in done if lins & set(x["документы"])) + len(lins & used),
                      "проверок_не_выполнено": sum(1 for x in skipped if lins & set(x["документы"])),
                      "не_прочитан": rel in bad_files}
    why = []
    if bad_files:
        why.append(f"не прочитано файлов: {len(bad_files)}")
    if untyped:
        why.append(f"не опознано документов (страниц): {len(untyped)}")
    if failed:
        why.append(f"не обработано документов: {len(failed)} (" + "; ".join(
            f"{Path(d['файл']).name}: {d['не_обработан'][:80]}" for d in failed) + ")")
    unparsed = [p for p in read["проблемы"] if p["вид"] == "сведения не разобраны"]
    if unparsed:
        why.append(f"не разобрано сведений в документах: {len(unparsed)}")
    if skipped:
        why.append(f"не выполнено проверок: {len(skipped)} из {len(journal)}")
    status = ST_NONE if not done else (ST_PARTIAL if why else ST_DONE)
    if not done:
        why.insert(0, "ни одна содержательная проверка не выполнена")
    return {"статус": status, "причины": why, "файлов": len(read["файлы"]),
            "файлов_не_прочитано": len(bad_files), "документов": len(docs),
            "документов_опознано": len(docs) - len(untyped), "документов_не_опознано": len(untyped),
            "документов_не_обработано": len(failed), "проверок": len(journal), "проверок_выполнено": len(done),
            "проверок_не_выполнено": len(skipped), "по_видам": by_rule, "по_файлам": files,
            "документы": [{"документ": d.get("_lineage"), "файл": d["файл"], "страницы": d["страницы"], "вид": d["тип"],
                           "не_обработан": d.get("не_обработан")} for d in docs]}


def run_key(rel, m):
    return f"P1|{m}|{rel}"


# ---- соответствие полей читателя фактам ядра ----

def _aosr(P, d, lin):
    F = d["поля"]
    P.fact(d, lin, "номер", "номер_документа", F.get("номер"))
    P.fact(d, lin, "дата", "дата", F.get("дата"))
    P.fact(d, lin, "п1.работы", "наименование", F.get("работы"), vtype="text")
    P.fact(d, lin, "п7.работы", "наименование", F.get("последующие_работы"), vtype="text")
    P.fact(d, lin, "п2.шифр", "шифр", F.get("шифр_проекта"), vtype="code")
    P.fact(d, lin, "п5.начало", "дата", F.get("начало"))
    P.fact(d, lin, "п5.окончание", "дата", F.get("окончание"))
    for i, r in enumerate(F.get("ссылки_ИС") or [], 1):
        P.fact(d, lin, f"п4.ИС{i}", "номер_документа", r)
    for i, mt in enumerate(F.get("материалы") or [], 1):
        fr = mt.get("фрагмент")
        if not fr or fr.get("value") is None:
            continue
        ql, q = fr["lines"], fr["value"]
        base = f"п3.материал{i}"
        P.fact(d, lin, f"{base}.наименование", "наименование", mt.get("наименование"), vtype="text", quote_lines=ql, quote=q)
        P.fact(d, lin, f"{base}.марка", "марка", mt.get("марка"), quote_lines=ql, quote=q)
        P.fact(d, lin, f"{base}.вид_документа", "наименование", mt.get("вид_документа"), vtype="text", quote_lines=ql,
               quote=q, value_raw=_raw_in(q, mt.get("вид_документа")))
        P.fact(d, lin, f"{base}.номер_документа", "номер_документа", mt.get("номер_документа"), quote_lines=ql, quote=q)
        P.fact(d, lin, f"{base}.срок_с", "срок_действия", mt.get("срок_с"), quote_lines=ql, quote=q)
        P.fact(d, lin, f"{base}.срок_по", "срок_действия", mt.get("срок_по"), quote_lines=ql, quote=q)


def _raw_in(text, v):
    """Дословное написание значения в тексте (без учёта регистра) — для значений, нормализованных читателем."""
    if not v or v.get("value") is None:
        return None
    m = re.search(re.escape(str(v["value"])).replace(r"\ ", r"\s+"), text, re.I)
    return m.group(0) if m else None


def _qd(P, d, lin):
    F = d["поля"]
    P.fact(d, lin, "номер", "номер_документа", F.get("номер"))
    for k in ("срок_с", "срок_по"):
        v = F.get(k)
        if v and v.get("value") is not None:
            P.fact(d, lin, k, "срок_действия", v, value_raw=_date_raw(v))
    P.fact(d, lin, "продукция", "наименование", F.get("продукция"), vtype="text")
    mk = F.get("марки")
    if mk and isinstance(mk.get("value"), list):
        for i, x in enumerate(mk["value"], 1):
            P.fact(d, lin, f"марки.{i}", "марка", dict(mk, value=x, raw=x))
    P.fact(d, lin, "изготовитель", "изготовитель", F.get("изготовитель"), vtype="text")


def _date_raw(v):
    """Дата документа качества: дословный фрагмент строки (OCR может разделять части пробелами)."""
    dd, mm, yy = v["value"].split(".")
    m = re.search(rf"{dd}\s?[.\s]\s?{mm}\s?[.\s]\s?{yy}", v["quote"])
    return m.group(0) if m else v["value"]


def _design(P, d, lin, key, what):
    for i, it in enumerate(d["поля"].get(key) or [], 1):
        P.fact(d, lin, f"{what}{i}.марка", "марка", it.get("марка"))
        if it.get("длина_м"):
            P.fact(d, lin, f"{what}{i}.длина", "длина", it["длина_м"], vtype="quantity", unit="м")
        if it.get("толщина_мм"):
            P.fact(d, lin, f"{what}{i}.толщина", "толщина", it["толщина_мм"], vtype="quantity", unit="мм")


def _scheme(P, d, lin):
    P.fact(d, lin, "номер", "номер_документа", d["поля"].get("номер"))
    _design(P, d, lin, "кабели", "кабель")
    _design(P, d, lin, "ленты", "лента")


def _project(P, d, lin):
    P.fact(d, lin, "шифр", "шифр", d["поля"].get("шифр"), vtype="code")
    _design(P, d, lin, "кабели", "кабель")
    _design(P, d, lin, "ленты", "лента")
    _design(P, d, lin, "подсыпки", "подсыпка")


def _estimate(P, d, lin):
    rel = d["файл"]
    items = d["поля"].get("позиции") or []
    nums = [x["номер"] for x in items]
    # совпадающие номера позиций (разделы, несколько смет на листе) не объединяются: ключ — порядковый номер
    # позиции в смете, номер по смете — отдельный факт «позицияK.номер»
    by_seq = len(set(nums)) != len(nums)
    for k, x in enumerate(items, 1):
        line = next(l for p in P.pages[rel] for l in p["lines"] if l["zone"] == x["zone"])
        cells = dict(line["cells"])
        coords = x["ячейки"]
        v = {"value": x["наименование"], "lines": [[line["page"], line["idx"]]], "needs_visual": False}
        n = k if by_seq else x["номер"]
        P.fact(d, lin, f"позиция{n}.номер", "номер_документа", v, value_raw=str(cells[coords[0]]), vtype="code")
        P.fact(d, lin, f"позиция{n}.наименование", "наименование", v, value_raw=str(cells[coords[2]]), vtype="text")
        P.fact(d, lin, f"позиция{n}.обоснование", "обоснование", v, value_raw=str(cells[coords[1]]), vtype="code")
        unit = cells.get(coords[3])
        P.fact(d, lin, f"позиция{n}.количество", "количество", v, value_raw=str(cells[coords[4]]), vtype="quantity",
               unit=str(unit) if unit not in (None, "") else None)


def _letter(P, d, lin):
    F = d["поля"]
    P.fact(d, lin, "номер", "номер_документа", F.get("номер"))
    P.fact(d, lin, "дата", "дата", F.get("дата"), value_raw=_date_raw(F["дата"]) if F.get("дата") else None)
    for i, r in enumerate(F.get("решения") or [], 1):
        v, t = r["value"], r["quote"]
        m = re.search(r"(не\s+)?согласован\w*", t, re.I)
        P.fact(d, lin, f"решение{i}.решение", "решение", r, value_raw=m.group(0) if m else v["решение"], vtype="text")
        P.fact(d, lin, f"решение{i}.текст", "наименование", r, value_raw=t, vtype="text")
        for k in ("замена_из", "замена_на"):
            if v.get(k):
                raw = _raw_in(t, {"value": v[k]})
                if raw:
                    P.fact(d, lin, f"решение{i}.{k}", "марка", r, value_raw=raw, vtype="code")


FACTS = {"АОСР": _aosr, "сертификат": _qd, "декларация": _qd, "исполнительная схема": _scheme, "РД": _project,
         "смета": _estimate, "письмо": _letter}


# ---- вывод читателя: файлы pto-reader-output/1 ----

def write_outputs(P, obj_root, out_dir, progress=None):
    """Файлы вывода читателя (по одному на файл и метод) и раздел reader_runs. Для страниц с текстовым слоем —
    отдельное OCR-чтение изображения тех же мест (блоки с той же зоной) для независимого подтверждения."""
    out_dir.mkdir(parents=True, exist_ok=True)
    runs, confirmations, stats = [], [], {}
    ocr_extra = {}
    for rel, pgs in sorted(P.confirm_pages.items()):
        if progress:
            progress(f"сверка текстового слоя с изображением: {rel}")
        words = PG.ocr_words(obj_root / rel, sorted(pgs))
        if "_error" in words:
            stats["ошибка"] = words["_error"]
            continue
        bl = ocr_extra.setdefault(rel, {})
        for (pg, zone), b in P.blocks.get((rel, "текстовый_слой"), {}).items():
            if b["bbox"] and pg in pgs:
                txt = PG.region_text(words.get(pg, []), b["bbox"])
                bl[(pg, zone)] = {"page": pg, "zone": zone, "field_path": "", "text": txt, "bbox": b["bbox"],
                                  "сверка": "изображение места текстового слоя"}
    for rel, req in sorted(P.value_confirm.items()):
        if progress:
            progress(f"сверка значений с изображением: {rel}")
        got = PG.ocr_crops(obj_root / rel, {pg: [(z, b) for z, b, _ in items] for pg, items in req.items()})
        if "_error" in got:
            stats["ошибка"] = got["_error"]
            continue
        bl = ocr_extra.setdefault(rel, {})
        for pg, items in req.items():
            for z, b, fld in items:
                bl[(pg, z)] = {"page": pg, "zone": z, "field_path": fld, "text": got.get(z, ""), "bbox": b,
                               "сверка": "изображение рамки значения текстового слоя"}
    keys = set(P.blocks) | {(rel, "ocr") for rel in ocr_extra}
    for rel, m in sorted(keys):
        blocks = dict(P.blocks.get((rel, m), {}))
        if m == "ocr":
            for k, b in ocr_extra.get(rel, {}).items():
                blocks.setdefault(k, b)
        if not blocks:
            continue
        tool = tool_of(m)
        fi = P.files[rel]
        out = {"format": PV.FORMAT, "tool": tool, "tool_version": tool_version(tool), "method": m,
               "input_sha256": fi["sha256"], "файл": rel, "читатель": f"pto_reader {VERSION}",
               "blocks": [blocks[k] for k in sorted(blocks, key=lambda k: (k[0], k[1]))]}
        safe = re.sub(r"[^\w.-]+", "_", f"{rel}.{m}")[-120:]
        path = out_dir / f"{safe}.json"
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        runs.append({"key": run_key(rel, m), "tool": tool, "tool_version": out["tool_version"], "method": m,
                     "file": rel, "input_sha256": fi["sha256"], "output": str(path), "launched_by": READER,
                     "params": {"читатель": VERSION, "dpi": PG.OCR_DPI if m == "ocr" else None,
                                "модели": P.read.get("OCR", {}).get("модели") if m == "ocr" else None},
                     "started": "", "finished": ""})
    # подтверждения: текстовый блок слоя ↔ блок OCR того же места
    for tb in P.text_blocks.values():
        if tb["method"] != "текстовый_слой":
            continue
        rel = P.lineages[tb["doc"]]["файл"]
        pg = tb["page"] + P.lineages[tb["doc"]]["страницы"][0] - 1
        b = ocr_extra.get(rel, {}).get((pg, tb["zone"]))
        if b is None:
            continue
        lvl = "значения" if tb["field_path"] else "строки"
        st = stats.setdefault(lvl, {"сверено": 0, "совпало": 0, "расходится": 0})
        st["сверено"] += 1
        same = " ".join(b["text"].split()) == " ".join(tb["text_raw"].split())
        st["совпало" if same else "расходится"] += 1
        confirmations.append({"text_block": tb["key"], "reader_run": run_key(rel, "ocr")})
    return runs, confirmations, stats


# ---- запуск ----

def run(object_dir, out_dir, engineer="инженер ПТО", progress=None, confirm=True, prefix="P1", review=True):
    """-> словарь результата (пути отчётов, сводка). out_dir — новая папка (проверка, отчёты), вне папки объекта."""
    t0 = time.time()
    obj = Path(object_dir).resolve()
    out = Path(out_dir).resolve()
    if not obj.is_dir():
        raise PtoError(f"папка объекта не найдена: {obj}")
    check_separate(out, obj)
    case = out / "проверка"
    if case.exists():
        raise PtoError(f"папка результата уже содержит проверку: {case} — укажите новую папку")
    say = progress or (lambda *_: None)
    say("чтение документов…")
    read = read_object(obj, progress=lambda n, k, rel: say(f"чтение {n}/{k}: {rel}"), keep_pages=True)
    P = Plan(read, case).build()
    if not confirm:
        P.confirm_pages, P.value_confirm = {}, {}
    say("создание проверки и опись файлов (SHA-256)…")
    s = Store.create(case, {"object_root": str(obj), "prefix": prefix, "name": obj.name}, engineer=engineer,
                     roles=[(READER, "reader")])
    try:
        I.intake(s, engineer)
        say("регистрация запусков читателя…")
        runs, confs, cstats = write_outputs(P, obj, case / "_вывод_читателя", say)
        M.load(s, {"documents": P.documents}, engineer, case, "P1: документы и места")
        M.load(s, {"reader_runs": runs, "text_blocks": list(P.text_blocks.values()), "confirmations": confs,
                   "evidence": list(P.evidence.values())}, READER, case, "P1: чтения и доказательства")
        M.load(s, {"subjects": list(P.subjects.values()), "facts": P.facts}, engineer, case, "P1: факты")
        say("междокументные проверки…")
        rid, props, summ = XD.run(s, engineer)
        stats = FI.process(s, rid, props, X.scope_for(s, XD.RULES), engineer)
        data = E.build(s)
        integrity = s.verify_log()
        prov = PV.verify(s)
        imm = I.verify_immutability(s)
        levels = {f"F{r['F']}": r["n"] for r in s.q("SELECT F, COUNT(*) AS n FROM fact GROUP BY F")}
        result = {"версия_читателя": VERSION, "объект": str(obj), "проверка": str(case),
                  "время_с": round(time.time() - t0, 1),
                  "чтение": {"файлов": len(read["файлы"]), "документов": len(read["документы"]),
                             "проблемы": read["проблемы"], "OCR": read.get("OCR")},
                  "ядро": {"документов": len(P.documents), "запусков_читателя": len(runs),
                           "текстовых_блоков": len(P.text_blocks), "доказательств": len(P.evidence),
                           "фактов": len(P.facts), "уровни_F": levels, "сверка_слоя_с_изображением": cstats,
                           "не_перенесено": P.unmapped},
                  "проверки": {k: v for k, v in summ.items() if k != "журнал"}, "журнал_проверок": summ["журнал"],
                  "замечания_учёт": stats, "целостность_журнала": integrity["целостность_подтверждена"],
                  "происхождение_подтверждено": prov["происхождение_подтверждено"],
                  "ошибки_происхождения": prov["ошибки"],
                  "исходники_не_изменены": imm["исходники_не_изменены"]}
        result["название_объекта"] = object_name(read)
        result["покрытие"] = coverage(read, P, summ["журнал"])   # уточняется ниже по доказательствам замечаний
        result["места"] = P.places
        say("отчёты…")
        from pto_reader import report
        issues = report.issue_view(s, data)
        result["замечания"] = issues
        result["пункты_заключения"] = report.build_groups(issues)
        result["покрытие"] = coverage(read, P, summ["журнал"], issues)
        if review:
            say("рецензирование: отметки и комментарии в копиях документов…")
            from pto_reader import review as RV
            result["рецензирование"] = RV.run(obj, out, result, issues, result["пункты_заключения"])
            result["исходники_не_изменены"] = I.verify_immutability(s)["исходники_не_изменены"]
        write_json(out / "Результат_проверки.json", result)
        paths = report.write_all(out, result, issues)
        result["отчёты"] = {k: str(v) for k, v in paths.items()}
        write_json(out / "Результат_проверки.json", result)
        say(f"готово: замечаний {len(issues)}, время {result['время_с']} с")
        return result
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description="Claude ПТО 1.4 P1-MVP.4: автоматическая проверка папки объекта")
    ap.add_argument("--object", required=True, help="папка с документами объекта (только чтение)")
    ap.add_argument("--out", required=True, help="новая папка для проверки и отчётов (вне папки объекта)")
    ap.add_argument("--engineer", default="инженер ПТО")
    ap.add_argument("--no-confirm", action="store_true", help="не сверять текстовый слой с изображением (быстрее, F1)")
    ap.add_argument("--no-review", action="store_true", help="не создавать копии документов с замечаниями")
    a = ap.parse_args()
    try:
        r = run(a.object, a.out, a.engineer, progress=lambda m: print(m, flush=True), confirm=not a.no_confirm,
              review=not a.no_review)
    except PtoError as e:
        print(f"ОШИБКА: {e}", file=sys.stderr)
        return 2
    print(json.dumps({k: r[k] for k in ("проверки", "замечания_учёт", "отчёты", "время_с")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
